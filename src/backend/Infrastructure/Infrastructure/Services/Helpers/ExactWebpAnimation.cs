using System.Buffers.Binary;
using ImageMagick;
using static BlogApp.Infrastructure.Services.Helpers.ImageProcessingSecurity;

namespace BlogApp.Infrastructure.Services.Helpers;

/// <summary>Writes full-canvas animation frames without codec frame merging or duration rounding.</summary>
internal static class ExactWebpAnimation
{
    private const uint MaximumField24 = 0xffffff;

    internal static async Task WriteAsync(MagickImageCollection images, string path, int? quality,
        uint repeatCount, IReadOnlyList<bool>? lossless, CancellationToken cancellationToken)
    {
        if (images.Count is <= 0 or > MaximumFrames || repeatCount > ushort.MaxValue)
            throw InvalidImage("The WebP animation exceeds the supported frame or loop limits.");

        var width = images[0].Width;
        var height = images[0].Height;
        await using var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
        output.Write("RIFF"u8);
        WriteUInt32(output, 0);
        output.Write("WEBP"u8);
        WriteExtendedHeader(output, width, height, alpha: false);
        WriteAnimationHeader(output, (ushort)repeatCount);

        var hasAlpha = false;
        for (var index = 0; index < images.Count; index++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var image = images[index];
            if (image.Width != width || image.Height != height)
                throw InvalidImage("The WebP frames do not share a canvas.");

            var duration = GetDuration(image);
            using var encoded = new BoundedFrameBuffer();
            var frameQuality = quality ?? (lossless?[index] == true ? 100 : 75);
            await MagickUploadCodec.WriteStillAsync(image, encoded, MagickFormat.WebP, frameQuality, cancellationToken);
            var payload = ReadStillPayload(encoded, width, height);
            if (output.Position + 24L + payload.Length > MaximumActiveBufferBytes)
                throw InvalidImage("The encoded WebP exceeds the output size limit.");
            WriteFrameHeader(output, width, height, duration, payload.Length);
            await output.WriteAsync(payload.Bytes, cancellationToken);
            hasAlpha |= payload.HasAlpha;
        }

        var length = checked((uint)output.Position);
        output.Position = 4;
        WriteUInt32(output, length - 8);
        if (hasAlpha)
        {
            output.Position = 12;
            WriteExtendedHeader(output, width, height, alpha: true);
        }
        await output.FlushAsync(cancellationToken);
    }

    private static uint GetDuration(IMagickImage<ushort> image)
    {
        var ticks = image.AnimationTicksPerSecond;
        if (ticks <= 0)
            throw InvalidImage("A WebP frame is missing its animation time base.");
        var denominator = (ulong)ticks;
        var milliseconds = ((ulong)image.AnimationDelay * 1000u + denominator / 2u) / denominator;
        if (milliseconds > MaximumField24)
            throw InvalidImage("A frame duration exceeds the WebP limit.");
        return (uint)milliseconds;
    }

    private static void WriteExtendedHeader(Stream output, uint width, uint height, bool alpha)
    {
        output.Write("VP8X"u8);
        WriteUInt32(output, 10);
        Span<byte> data = stackalloc byte[10];
        data.Clear();
        data[0] = alpha ? (byte)0x12 : (byte)0x02;
        PutUInt24(data[4..], width - 1);
        PutUInt24(data[7..], height - 1);
        output.Write(data);
    }

    private static void WriteAnimationHeader(Stream output, ushort repeatCount)
    {
        output.Write("ANIM"u8);
        WriteUInt32(output, 6);
        Span<byte> data = stackalloc byte[6];
        data.Clear();
        BinaryPrimitives.WriteUInt16LittleEndian(data[4..], repeatCount);
        output.Write(data);
    }

    private static void WriteFrameHeader(Stream output, uint width, uint height, uint duration, int payloadSize)
    {
        output.Write("ANMF"u8);
        WriteUInt32(output, checked((uint)payloadSize + 16u));
        Span<byte> data = stackalloc byte[16];
        data.Clear();
        PutUInt24(data[6..], width - 1);
        PutUInt24(data[9..], height - 1);
        PutUInt24(data[12..], duration);
        data[15] = 0x02; // The full-canvas frame replaces the previous canvas.
        output.Write(data);
    }

    private static void WriteUInt32(Stream output, uint value)
    {
        Span<byte> bytes = stackalloc byte[4];
        BinaryPrimitives.WriteUInt32LittleEndian(bytes, value);
        output.Write(bytes);
    }

    private static void PutUInt24(Span<byte> bytes, uint value)
    {
        bytes[0] = (byte)value;
        bytes[1] = (byte)(value >> 8);
        bytes[2] = (byte)(value >> 16);
    }

    private readonly record struct StillPayload(ReadOnlyMemory<byte> Bytes, bool HasAlpha)
    {
        internal int Length => Bytes.Length;
    }

    private static StillPayload ReadStillPayload(MemoryStream encoded, uint width, uint height)
    {
        var bytes = encoded.GetBuffer().AsSpan(0, checked((int)encoded.Length));
        if (bytes.Length < 20 || !bytes[..4].SequenceEqual("RIFF"u8) || !bytes.Slice(8, 4).SequenceEqual("WEBP"u8)
            || BinaryPrimitives.ReadUInt32LittleEndian(bytes[4..]) != bytes.Length - 8)
            throw InvalidImage("The encoder returned an invalid WebP frame.");

        var start = 12;
        if (bytes.Slice(start, 4).SequenceEqual("VP8X"u8))
        {
            if (BinaryPrimitives.ReadUInt32LittleEndian(bytes[(start + 4)..]) != 10 || bytes.Length < 38)
                throw InvalidImage("The encoder returned an invalid WebP frame header.");
            start += 18;
        }

        var pixelStart = start;
        var alpha = bytes.Slice(pixelStart, 4).SequenceEqual("ALPH"u8);
        if (alpha)
        {
            pixelStart = ChunkEnd(bytes, pixelStart);
            if (bytes.Length - pixelStart < 8)
                throw InvalidImage("The encoded WebP has no pixel data.");
        }
        var type = bytes.Slice(pixelStart, 4);
        var end = ChunkEnd(bytes, pixelStart);
        if (end != bytes.Length)
            throw InvalidImage("The encoder returned unexpected WebP frame chunks.");
        var pixels = bytes[(pixelStart + 8)..];
        if (type.SequenceEqual("VP8L"u8) && !alpha && pixels.Length >= 5 && pixels[0] == 0x2f)
        {
            var header = BinaryPrimitives.ReadUInt32LittleEndian(pixels[1..]);
            if ((header & 0x3fff) + 1 != width || ((header >> 14) & 0x3fff) + 1 != height)
                throw InvalidImage("The encoded WebP has incorrect frame dimensions.");
            alpha = (header & (1u << 28)) != 0;
        }
        else if (!type.SequenceEqual("VP8 "u8) || pixels.Length < 10
            || (BinaryPrimitives.ReadUInt16LittleEndian(pixels[6..]) & 0x3fff) != width
            || (BinaryPrimitives.ReadUInt16LittleEndian(pixels[8..]) & 0x3fff) != height)
        {
            throw InvalidImage("The encoder returned invalid WebP pixels.");
        }
        return new StillPayload(encoded.GetBuffer().AsMemory(start, end - start), alpha);
    }

    private static int ChunkEnd(ReadOnlySpan<byte> bytes, int start)
    {
        var length = BinaryPrimitives.ReadUInt32LittleEndian(bytes[(start + 4)..]);
        var end = start + 8L + length + (length & 1);
        return end <= bytes.Length ? (int)end : throw InvalidImage("The encoder returned truncated WebP pixels.");
    }

    private sealed class BoundedFrameBuffer : MemoryStream
    {
        public override void Write(byte[] buffer, int offset, int count)
        {
            ValidateLength(Position + count);
            base.Write(buffer, offset, count);
        }

        public override void Write(ReadOnlySpan<byte> buffer)
        {
            ValidateLength(Position + buffer.Length);
            base.Write(buffer);
        }

        public override void WriteByte(byte value)
        {
            ValidateLength(Position + 1);
            base.WriteByte(value);
        }

        public override void SetLength(long value)
        {
            ValidateLength(value);
            base.SetLength(value);
        }

        private static void ValidateLength(long length)
        {
            if (length > MaximumActiveBufferBytes)
                throw InvalidImage("The encoded WebP frame exceeds the output size limit.");
        }
    }
}
