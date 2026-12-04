using System.Buffers;
using System.Buffers.Binary;
using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Core.Domain.Exceptions;
using ImageMagick;

namespace BlogApp.Infrastructure.Services.Helpers;

/// <summary>Bounds image containers and holds native pixel-cache limits for each upload.</summary>
internal static class ImageProcessingSecurity
{
    internal const int MaximumInputBytes = 10 * 1024 * 1024;
    internal const int MaximumDimension = 16_384;
    internal const int MaximumFrames = 100;
    internal const long MaximumCanvasPixels = 12L * 1024 * 1024;
    internal const long MaximumActiveBufferBytes = 128L * 1024 * 1024;
    private const int MaximumContainerChunks = 16_384;

    // The gate covers copying, identification, decoding, transforms and all output encoding.
    private static readonly SemaphoreSlim ProcessingGate = new(1, 1);
    internal static async Task<ProcessingSession> EnterAsync(CancellationToken cancellationToken)
    {
        await ProcessingGate.WaitAsync(cancellationToken).ConfigureAwait(false);
        try
        {
            return new ProcessingSession();
        }
        catch
        {
            ProcessingGate.Release();
            throw;
        }
    }

    internal static ImageUploadOptions ValidateOptions(ImageUploadOptions options)
    {
        // Take a snapshot so another owner of the mutable options cannot change allocation sizes later.
        var snapshot = new ImageUploadOptions
        {
            MaxWidth = options.MaxWidth,
            MaxHeight = options.MaxHeight,
            Quality = options.Quality,
            ConvertToWebP = options.ConvertToWebP,
            GenerateThumbnail = options.GenerateThumbnail,
            ThumbnailWidth = options.ThumbnailWidth,
            ThumbnailHeight = options.ThumbnailHeight
        };

        ValidateSize(snapshot.MaxWidth, snapshot.MaxHeight, "Options");
        ValidateSize(snapshot.ThumbnailWidth, snapshot.ThumbnailHeight, "Options");
        if (snapshot.Quality is < 0 or > 100)
            throw new ValidationException("Options", "Image quality must be between 0 and 100.");

        return snapshot;
    }

    internal static async Task<MemoryStream> CopyInputAsync(Stream input, CancellationToken cancellationToken)
    {
        if (!input.CanRead)
            throw InvalidImage("The image stream must be readable.");

        var initialCapacity = 0;
        if (input.CanSeek)
        {
            var length = input.Length;
            if (length < 0 || length > MaximumInputBytes)
                throw InvalidImage("Image files must not exceed 10 MB.");
            initialCapacity = (int)length;
            input.Position = 0;
        }

        var output = new MemoryStream(initialCapacity);
        try
        {
            var buffer = new byte[64 * 1024];
            while (true)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var remaining = MaximumInputBytes - (int)output.Length;
                var read = await input.ReadAsync(buffer.AsMemory(0, Math.Min(buffer.Length, remaining + 1)), cancellationToken)
                    .ConfigureAwait(false);
                cancellationToken.ThrowIfCancellationRequested();
                if (read == 0)
                    break;
                if (read > remaining)
                    throw InvalidImage("Image files must not exceed 10 MB.");
                output.Write(buffer, 0, read);
            }

            if (output.Length == 0)
                throw InvalidImage("No image was uploaded.");
            output.Position = 0;
            return output;
        }
        catch
        {
            output.Dispose();
            throw;
        }
    }

    internal static int ValidateSize(int width, int height, string property = "File")
    {
        if (width is <= 0 or > MaximumDimension || height is <= 0 or > MaximumDimension ||
            (long)width * height > MaximumCanvasPixels)
            throw new ValidationException(property, "Image dimensions exceed the supported processing limits.");

        return (int)((long)width * height);
    }

    internal static void ValidatePlannedPixels(int width, int height, int frames, ImageUploadOptions options)
    {
        var canvasPixels = (long)ValidateSize(width, height) * frames;
        if (frames is <= 0 or > MaximumFrames || canvasPixels > MaximumCanvasPixels)
            throw InvalidImage("The image has too many frames or decoded pixels.");
        var thumbnailPixels = options.GenerateThumbnail
            ? (long)options.ThumbnailWidth * options.ThumbnailHeight * frames
            : 0;
        if (canvasPixels + thumbnailPixels > MaximumCanvasPixels)
            throw new ValidationException("Options", "The image and planned thumbnails exceed the combined pixel budget.");
    }

    internal static void ValidateDecodedImage(MagickImageCollection images, int width, int height, int frames)
    {
        if (images.Count != frames || images.Any(frame => frame.Width != width || frame.Height != height))
            throw InvalidImage("The decoded image does not match its validated container.");
    }

    internal sealed record ContainerInfo(int Width, int Height, int Frames, bool Animated,
        IReadOnlyList<uint>? Durations = null, uint RepeatCount = 1, IReadOnlyList<bool>? Lossless = null);

    internal static ContainerInfo InspectWebp(MemoryStream input, CancellationToken cancellationToken)
    {
        var bytes = input.GetBuffer().AsSpan(0, (int)input.Length);
        if (bytes.Length < 12 || !bytes[..4].SequenceEqual("RIFF"u8) || !bytes.Slice(8, 4).SequenceEqual("WEBP"u8))
            throw InvalidImage("Invalid WebP image.");

        var end = (long)BinaryPrimitives.ReadUInt32LittleEndian(bytes.Slice(4, 4)) + 8;
        if (end < 12 || end != bytes.Length)
            throw InvalidImage("Invalid WebP container length.");

        long position = 12;
        var frames = 0;
        var chunks = 0;
        var canvasWidth = 0;
        var canvasHeight = 0;
        var hasExtendedHeader = false;
        var animationDeclared = false;
        var hasAnimation = false;
        var metadataAfterFrames = false;
        var durations = new List<uint>();
        var lossless = new List<bool>();
        uint repeatCount = 1;
        var hasStillPixels = false;
        while (position < end)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (++chunks > MaximumContainerChunks || end - position < 8)
                throw InvalidImage("Truncated WebP chunk.");
            var offset = (int)position;
            var length = BinaryPrimitives.ReadUInt32LittleEndian(bytes.Slice(offset + 4, 4));
            var next = position + 8 + length + (length & 1);
            if (next > end)
                throw InvalidImage("Truncated WebP chunk.");
            var type = bytes.Slice(offset, 4);
            var data = bytes.Slice(offset + 8, (int)length);
            if (type.SequenceEqual("VP8X"u8))
            {
                if (hasExtendedHeader || position != 12 || length != 10)
                    throw InvalidImage("Invalid extended WebP header.");
                hasExtendedHeader = true;
                animationDeclared = (data[0] & 2) != 0;
                canvasWidth = ReadUInt24(data.Slice(4, 3)) + 1;
                canvasHeight = ReadUInt24(data.Slice(7, 3)) + 1;
                ValidateSize(canvasWidth, canvasHeight);
            }
            else if (type.SequenceEqual("ANIM"u8))
            {
                if (!animationDeclared || hasAnimation || length != 6)
                    throw InvalidImage("Invalid WebP animation header.");
                hasAnimation = true;
                repeatCount = BinaryPrimitives.ReadUInt16LittleEndian(data[4..]);
            }
            else if (type.SequenceEqual("ANMF"u8))
            {
                if (!hasAnimation || metadataAfterFrames || ++frames > MaximumFrames)
                    throw InvalidImage("Invalid WebP animation frame count or ordering.");
                lossless.Add(ValidateWebpFrame(data, canvasWidth, canvasHeight));
                durations.Add((uint)ReadUInt24(data.Slice(12, 3)));
                if ((long)canvasWidth * canvasHeight * frames > MaximumCanvasPixels)
                    throw InvalidImage("The image has too many decoded pixels.");
            }
            else if (type.SequenceEqual("ICCP"u8) || type.SequenceEqual("EXIF"u8) || type.SequenceEqual("XMP "u8))
            {
                if (hasAnimation && type.SequenceEqual("ICCP"u8))
                    throw InvalidImage("WebP color profiles must precede animation data.");
                metadataAfterFrames |= hasAnimation;
            }
            else if (type.SequenceEqual("VP8 "u8) || type.SequenceEqual("VP8L"u8) || type.SequenceEqual("ALPH"u8))
            {
                if (animationDeclared || hasAnimation)
                    throw InvalidImage("Animation pixels must be inside a WebP frame.");
                if (!type.SequenceEqual("ALPH"u8))
                {
                    if (hasStillPixels)
                        throw InvalidImage("A still WebP must contain one pixel chunk.");
                    hasStillPixels = true;
                    lossless.Add(type.SequenceEqual("VP8L"u8));
                    var (width, height) = ReadWebpPixelSize(type, data);
                    if (hasExtendedHeader && (width != canvasWidth || height != canvasHeight))
                        throw InvalidImage("The WebP pixel dimensions do not match the canvas.");
                    (canvasWidth, canvasHeight) = (width, height);
                }
            }
            else
            {
                throw InvalidImage("The WebP chunk type is not supported for upload processing.");
            }
            position = next;
        }

        if (animationDeclared != hasAnimation || (hasAnimation ? frames == 0 : !hasStillPixels))
            throw InvalidImage("Incomplete WebP animation.");
        return new ContainerInfo(canvasWidth, canvasHeight, Math.Max(1, frames), hasAnimation, durations, repeatCount, lossless);
    }

    private static int ReadUInt24(ReadOnlySpan<byte> bytes) => bytes[0] | (bytes[1] << 8) | (bytes[2] << 16);

    private static (int Width, int Height) ReadWebpPixelSize(ReadOnlySpan<byte> type, ReadOnlySpan<byte> data)
    {
        int width, height;
        if (type.SequenceEqual("VP8L"u8) && data.Length >= 5 && data[0] == 0x2f && (data[4] >> 5) == 0)
        {
            var header = BinaryPrimitives.ReadUInt32LittleEndian(data[1..]);
            width = (int)(header & 0x3fff) + 1;
            height = (int)((header >> 14) & 0x3fff) + 1;
        }
        else if (type.SequenceEqual("VP8 "u8) && data.Length >= 10 && (data[0] & 1) == 0
            && data[3] == 0x9d && data[4] == 0x01 && data[5] == 0x2a)
        {
            width = BinaryPrimitives.ReadUInt16LittleEndian(data[6..]) & 0x3fff;
            height = BinaryPrimitives.ReadUInt16LittleEndian(data[8..]) & 0x3fff;
        }
        else
        {
            throw InvalidImage("Invalid WebP pixel header.");
        }
        ValidateSize(width, height);
        return (width, height);
    }

    private static bool ValidateWebpFrame(ReadOnlySpan<byte> data, int canvasWidth, int canvasHeight)
    {
        if (data.Length < 24)
            throw InvalidImage("Truncated WebP animation frame.");
        var x = ReadUInt24(data[..3]) * 2;
        var y = ReadUInt24(data.Slice(3, 3)) * 2;
        var width = ReadUInt24(data.Slice(6, 3)) + 1;
        var height = ReadUInt24(data.Slice(9, 3)) + 1;
        if ((long)x + width > canvasWidth || (long)y + height > canvasHeight)
            throw InvalidImage("Invalid WebP frame dimensions.");

        var position = 16;
        var hasAlpha = data.Slice(position, 4).SequenceEqual("ALPH"u8);
        if (hasAlpha)
        {
            var alphaLength = BinaryPrimitives.ReadUInt32LittleEndian(data.Slice(position + 4, 4));
            var afterAlpha = (long)position + 8 + alphaLength + (alphaLength & 1);
            if (afterAlpha > data.Length - 8)
                throw InvalidImage("Truncated WebP alpha chunk.");
            position = (int)afterAlpha;
        }

        var type = data.Slice(position, 4);
        if (!type.SequenceEqual("VP8 "u8) && !(type.SequenceEqual("VP8L"u8) && !hasAlpha))
            throw InvalidImage("Invalid WebP frame pixel chunk.");
        var pixelLength = BinaryPrimitives.ReadUInt32LittleEndian(data.Slice(position + 4, 4));
        if ((long)position + 8 + pixelLength + (pixelLength & 1) != data.Length)
            throw InvalidImage("The WebP frame does not match its chunk envelope.");
        if (ReadWebpPixelSize(type, data.Slice(position + 8, (int)pixelLength)) != (width, height))
            throw InvalidImage("The WebP animation frame pixels do not match its dimensions.");
        return type.SequenceEqual("VP8L"u8);
    }

    internal static int CountPngFrames(MemoryStream input, CancellationToken cancellationToken) =>
        InspectPng(input, cancellationToken).Frames;

    // A non-animated IDAT default image counts as a separately stored frame.
    internal static ContainerInfo InspectPng(MemoryStream input, CancellationToken cancellationToken)
    {
        var bytes = input.GetBuffer().AsSpan(0, (int)input.Length);
        ReadOnlySpan<byte> signature = [137, 80, 78, 71, 13, 10, 26, 10];
        if (bytes.Length < 8 || !bytes[..8].SequenceEqual(signature))
            throw InvalidImage("Invalid PNG image.");

        long position = 8;
        var chunks = 0;
        var width = 0;
        var height = 0;
        uint? declaredFrames = null;
        var frameControls = 0;
        var hasDefaultData = false;
        var rootIncluded = false;
        var currentFrameIsRoot = false;
        var frameNeedsData = false;
        var frameControlAfterDefault = false;
        var previousChunkWasFrameData = false;

        while (position < bytes.Length)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (++chunks > MaximumContainerChunks || bytes.Length - position < 12)
                throw InvalidImage("Invalid PNG chunk envelope.");
            var offset = (int)position;
            var length = BinaryPrimitives.ReadUInt32BigEndian(bytes.Slice(offset, 4));
            var next = position + 12 + length;
            if (next > bytes.Length)
                throw InvalidImage("Truncated PNG chunk.");
            var type = bytes.Slice(offset + 4, 4);
            var data = bytes.Slice(offset + 8, (int)length);

            // PNG chunk types are four ASCII letters. Enforce one envelope
            // interpretation before handing image bytes to a codec.
            foreach (var value in type)
            {
                if ((value < 'A' || value > 'Z') && (value < 'a' || value > 'z'))
                    throw InvalidImage("Invalid PNG chunk type.");
            }

            if (type.SequenceEqual("IHDR"u8))
            {
                if (chunks != 1 || length != 13)
                    throw InvalidImage("Invalid PNG header.");
                var headerWidth = BinaryPrimitives.ReadUInt32BigEndian(data[..4]);
                var headerHeight = BinaryPrimitives.ReadUInt32BigEndian(data.Slice(4, 4));
                if (headerWidth > MaximumDimension || headerHeight > MaximumDimension)
                    throw InvalidImage("Image dimensions exceed the supported processing limits.");
                width = (int)headerWidth;
                height = (int)headerHeight;
                ValidateSize(width, height);
            }
            else if (chunks == 1)
            {
                throw InvalidImage("The PNG header must be first.");
            }
            else if (type.SequenceEqual("acTL"u8))
            {
                if (declaredFrames.HasValue || hasDefaultData || length != 8)
                    throw InvalidImage("Invalid PNG animation control.");
                declaredFrames = BinaryPrimitives.ReadUInt32BigEndian(data[..4]);
                if (declaredFrames is 0 or > MaximumFrames)
                    throw InvalidImage("The image has too many frames.");
            }
            else if (type.SequenceEqual("fcTL"u8))
            {
                if (!declaredFrames.HasValue || frameNeedsData || length != 26 || ++frameControls > MaximumFrames)
                    throw InvalidImage("Invalid PNG frame control.");
                currentFrameIsRoot = !hasDefaultData;
                rootIncluded |= currentFrameIsRoot;
                frameControlAfterDefault |= hasDefaultData;
                frameNeedsData = true;
                var frameWidth = BinaryPrimitives.ReadUInt32BigEndian(data.Slice(4, 4));
                var frameHeight = BinaryPrimitives.ReadUInt32BigEndian(data.Slice(8, 4));
                var x = BinaryPrimitives.ReadUInt32BigEndian(data.Slice(12, 4));
                var y = BinaryPrimitives.ReadUInt32BigEndian(data.Slice(16, 4));
                if (frameWidth == 0 || frameHeight == 0 || (long)x + frameWidth > width || (long)y + frameHeight > height)
                    throw InvalidImage("Invalid PNG frame dimensions.");
            }
            else if (type.SequenceEqual("IDAT"u8))
            {
                if (frameControlAfterDefault)
                    throw InvalidImage("Invalid PNG default-frame data order.");
                hasDefaultData = true;
                if (currentFrameIsRoot)
                    frameNeedsData = false;
            }
            else if (type.SequenceEqual("fdAT"u8))
            {
                // Each frame's pixel chunks form one adjacent data group.
                if (!declaredFrames.HasValue || !hasDefaultData || currentFrameIsRoot || frameControls == 0 || length < 4 ||
                    (!frameNeedsData && !previousChunkWasFrameData))
                    throw InvalidImage("Invalid PNG animation-frame data.");
                frameNeedsData = false;
            }
            else if (type.SequenceEqual("IEND"u8))
            {
                if (length != 0 || !hasDefaultData || frameNeedsData || next != bytes.Length ||
                    (declaredFrames.HasValue && declaredFrames.Value != frameControls))
                    throw InvalidImage("Incomplete PNG animation or chunk envelope.");
                var frames = declaredFrames.HasValue ? frameControls + (rootIncluded ? 0 : 1) : 1;
                if (frames > MaximumFrames || (long)width * height * frames > MaximumCanvasPixels)
                    throw InvalidImage("The image has too many frames or decoded pixels.");
                return new ContainerInfo(width, height, frames, declaredFrames.HasValue);
            }

            previousChunkWasFrameData = type.SequenceEqual("fdAT"u8);
            position = next;
        }

        throw InvalidImage("The PNG end chunk is missing.");
    }

    internal static void RemovePngIccChunks(MemoryStream input, CancellationToken cancellationToken, bool stripMetadata = false)
    {
        // Remove opaque ICC envelopes before any codec can inflate the profile.
        var bytes = input.GetBuffer().AsSpan(0, (int)input.Length);
        var write = 8;
        var position = 8;
        var chunks = 0;
        while (position < bytes.Length)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (++chunks > MaximumContainerChunks || bytes.Length - position < 12)
                throw InvalidImage("Invalid PNG chunk envelope.");
            var length = BinaryPrimitives.ReadUInt32BigEndian(bytes.Slice(position, 4));
            var total = 12L + length;
            if (total > bytes.Length - position)
                throw InvalidImage("Truncated PNG chunk.");
            var type = bytes.Slice(position + 4, 4);
            var discard = type.SequenceEqual("iCCP"u8) || stripMetadata && (type.SequenceEqual("eXIf"u8)
                || type.SequenceEqual("iTXt"u8) || type.SequenceEqual("zTXt"u8) || type.SequenceEqual("tEXt"u8));
            if (!discard)
            {
                bytes.Slice(position, (int)total).CopyTo(bytes[write..]);
                write += (int)total;
            }
            position += (int)total;
        }
        input.SetLength(write);
        input.Position = 0;
    }

    internal static ValidationException InvalidImage(string message) => new("File", message);

    internal sealed class ProcessingSession : IDisposable
    {
        private int disposed;
        private readonly ulong oldMemory = ResourceLimits.Memory;
        private readonly ulong oldRequest = ResourceLimits.MaxMemoryRequest;
        private readonly ulong oldDisk = ResourceLimits.Disk;
        private readonly ulong oldArea = ResourceLimits.Area;
        private readonly ulong oldWidth = ResourceLimits.Width;
        private readonly ulong oldHeight = ResourceLimits.Height;
        private readonly ulong oldList = ResourceLimits.ListLength;
        private readonly ulong oldThreads = ResourceLimits.Thread;

        internal ProcessingSession()
        {
            try
            {
                ResourceLimits.Memory = Math.Min(oldMemory, MaximumActiveBufferBytes);
                ResourceLimits.MaxMemoryRequest = Math.Min(oldRequest, MaximumActiveBufferBytes);
                ResourceLimits.Disk = 0;
                // Magick uses exclusive resource thresholds. Container validation
                // and the post-decode equality check enforce the inclusive limits.
                ResourceLimits.Area = Math.Min(oldArea, (ulong)MaximumCanvasPixels + 1);
                ResourceLimits.Width = Math.Min(oldWidth, MaximumDimension + 1u);
                ResourceLimits.Height = Math.Min(oldHeight, MaximumDimension + 1u);
                ResourceLimits.ListLength = Math.Min(oldList, MaximumFrames + 1u);
                ResourceLimits.Thread = 1;
            }
            catch
            {
                RestoreLimits();
                throw;
            }
        }

        private void RestoreLimits()
        {
            ResourceLimits.Thread = oldThreads;
            ResourceLimits.ListLength = oldList;
            ResourceLimits.Height = oldHeight;
            ResourceLimits.Width = oldWidth;
            ResourceLimits.Area = oldArea;
            ResourceLimits.Disk = oldDisk;
            ResourceLimits.MaxMemoryRequest = oldRequest;
            ResourceLimits.Memory = oldMemory;
        }

        public void Dispose()
        {
            if (Interlocked.Exchange(ref disposed, 1) != 0)
                return;
            try { RestoreLimits(); }
            finally { ProcessingGate.Release(); }
        }
    }
}
