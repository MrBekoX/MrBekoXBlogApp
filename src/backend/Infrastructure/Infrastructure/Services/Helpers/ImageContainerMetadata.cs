using System.Buffers.Binary;
using static BlogApp.Infrastructure.Services.Helpers.ImageProcessingSecurity;

namespace BlogApp.Infrastructure.Services.Helpers;

internal static class ImageContainerMetadata
{
    private const int MaximumBlocks = 16_384;

    internal static ContainerInfo InspectAndStripGif(MemoryStream input, CancellationToken cancellationToken)
    {
        var bytes = input.GetBuffer().AsSpan(0, checked((int)input.Length));
        if (bytes.Length < 13 || (!bytes[..6].SequenceEqual("GIF87a"u8) && !bytes[..6].SequenceEqual("GIF89a"u8)))
            throw InvalidImage("Invalid GIF header.");
        var width = BinaryPrimitives.ReadUInt16LittleEndian(bytes[6..]);
        var height = BinaryPrimitives.ReadUInt16LittleEndian(bytes[8..]);
        var pixels = ValidateSize(width, height);
        var position = 13 + ColorTableLength(bytes[10]);
        var write = position;
        var durations = new List<uint>();
        uint delay = 0;
        uint repeatCount = 1;
        var hasLoop = false;
        for (var blocks = 0; blocks < MaximumBlocks && position < bytes.Length; blocks++)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var start = position;
            var kind = bytes[position++];
            if (kind == 0x3b && position == bytes.Length && durations.Count > 0)
            {
                bytes[write++] = kind;
                input.SetLength(write);
                input.Position = 0;
                return new ContainerInfo(width, height, durations.Count, hasLoop || durations.Count > 1, durations, repeatCount);
            }
            if (kind == 0x2c && bytes.Length - position >= 10)
            {
                var x = BinaryPrimitives.ReadUInt16LittleEndian(bytes[position..]);
                var y = BinaryPrimitives.ReadUInt16LittleEndian(bytes[(position + 2)..]);
                var frameWidth = BinaryPrimitives.ReadUInt16LittleEndian(bytes[(position + 4)..]);
                var frameHeight = BinaryPrimitives.ReadUInt16LittleEndian(bytes[(position + 6)..]);
                if (frameWidth == 0 || frameHeight == 0 || x + frameWidth > width || y + frameHeight > height)
                    throw InvalidImage("Invalid GIF frame dimensions.");
                durations.Add(delay);
                if (durations.Count > MaximumFrames || (long)pixels * durations.Count > MaximumCanvasPixels)
                    throw InvalidImage("The image has too many frames or decoded pixels.");
                delay = 0;
                position += 10 + ColorTableLength(bytes[position + 8]);
                SkipGifData(bytes, ref position, cancellationToken);
                CopyGifBlock(bytes, start, position, ref write);
                continue;
            }
            if (kind != 0x21 || position >= bytes.Length)
                break;
            var label = bytes[position++];
            var loop = false;
            if (label == 0xf9)
            {
                if (bytes.Length - position < 6 || bytes[position] != 4 || bytes[position + 5] != 0)
                    throw InvalidImage("Invalid GIF frame control.");
                delay = BinaryPrimitives.ReadUInt16LittleEndian(bytes[(position + 2)..]) * 10u;
            }
            else if (label == 0xff && bytes.Length - position >= 17 && bytes[position] == 11
                     && (bytes.Slice(position + 1, 11).SequenceEqual("NETSCAPE2.0"u8)
                         || bytes.Slice(position + 1, 11).SequenceEqual("ANIMEXTS1.0"u8))
                     && bytes[position + 12] == 3 && bytes[position + 13] == 1 && bytes[position + 16] == 0)
            {
                repeatCount = BinaryPrimitives.ReadUInt16LittleEndian(bytes[(position + 14)..]);
                hasLoop = true;
                loop = true;
            }
            SkipGifData(bytes, ref position, cancellationToken);
            // Keep pixel frames, graphic control and the exact loop extension.
            // Skip comments and opaque application/profile data before native parsing.
            if (label == 0xf9 || loop)
            {
                var outputStart = write;
                CopyGifBlock(bytes, start, position, ref write);
                if (loop)
                    "NETSCAPE2.0"u8.CopyTo(bytes[(outputStart + 3)..]);
            }
        }
        throw InvalidImage("Incomplete GIF container.");
    }

    private static int ColorTableLength(byte flags) => (flags & 0x80) != 0 ? 3 * (2 << (flags & 7)) : 0;

    private static void CopyGifBlock(Span<byte> bytes, int start, int end, ref int write)
    {
        bytes[start..end].CopyTo(bytes[write..]);
        write += end - start;
    }

    private static void SkipGifData(ReadOnlySpan<byte> bytes, ref int position, CancellationToken cancellationToken)
    {
        while (position < bytes.Length)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var length = bytes[position++];
            if (length == 0)
                return;
            position += length;
        }
        throw InvalidImage("Truncated GIF data block.");
    }

    internal static ContainerInfo InspectAndStripJpeg(MemoryStream input, CancellationToken cancellationToken)
    {
        var bytes = input.GetBuffer().AsSpan(0, checked((int)input.Length));
        if (bytes.Length < 4 || bytes[0] != 0xff || bytes[1] != 0xd8)
            throw InvalidImage("Invalid JPEG header.");

        int read = 2, write = 2, width = 0, height = 0, segments = 0;
        var scanning = false;
        while (read < bytes.Length)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var segmentStart = read;
            if (scanning)
            {
                var markerOffset = bytes[read..].IndexOf((byte)0xff);
                if (markerOffset < 0)
                    break;
                read += markerOffset;
                bytes[segmentStart..read].CopyTo(bytes[write..]);
                write += markerOffset;
                segmentStart = read;
            }
            if (bytes[read] != 0xff)
                throw InvalidImage("Invalid JPEG segment.");
            while (++read < bytes.Length && bytes[read] == 0xff) { }
            if (read >= bytes.Length)
                break;
            var marker = bytes[read++];
            if (scanning && (marker == 0 || marker is >= 0xd0 and <= 0xd7))
            {
                bytes[segmentStart..read].CopyTo(bytes[write..]);
                write += read - segmentStart;
                continue;
            }
            if (marker == 0xd9 && width != 0)
            {
                bytes[segmentStart..read].CopyTo(bytes[write..]);
                input.SetLength(write + read - segmentStart);
                input.Position = 0;
                return new ContainerInfo(width, height, 1, false);
            }
            if (++segments > MaximumBlocks || bytes.Length - read < 2 || marker is 0 or 0xd8)
                break;
            var length = BinaryPrimitives.ReadUInt16BigEndian(bytes[read..]);
            if (length < 2 || length > bytes.Length - read)
                break;
            if (marker is >= 0xc0 and <= 0xcf and not (0xc4 or 0xc8 or 0xcc))
            {
                if (length < 8 || width != 0)
                    throw InvalidImage("Invalid JPEG frame header.");
                height = BinaryPrimitives.ReadUInt16BigEndian(bytes[(read + 3)..]);
                width = BinaryPrimitives.ReadUInt16BigEndian(bytes[(read + 5)..]);
                ValidateSize(width, height);
            }
            scanning = marker == 0xda;
            read += length;
            // Remove opaque EXIF, XMP, ICC, IPTC and comment segments before native decoding.
            if (marker is not (0xe1 or 0xe2 or 0xed or 0xfe))
            {
                bytes[segmentStart..read].CopyTo(bytes[write..]);
                write += read - segmentStart;
            }
        }
        throw InvalidImage("Incomplete JPEG container.");
    }

    internal static void StripWebpProfiles(MemoryStream input, CancellationToken cancellationToken)
    {
        // The caller has already validated every chunk envelope and the RIFF length.
        var bytes = input.GetBuffer().AsSpan(0, checked((int)input.Length));
        var write = 12;
        for (var read = 12; read < bytes.Length;)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var type = bytes.Slice(read, 4);
            var length = BinaryPrimitives.ReadUInt32LittleEndian(bytes[(read + 4)..]);
            var total = checked((int)(8 + length + (length & 1)));
            if (!type.SequenceEqual("ICCP"u8) && !type.SequenceEqual("EXIF"u8) && !type.SequenceEqual("XMP "u8))
            {
                if (type.SequenceEqual("VP8X"u8))
                    bytes[read + 8] &= 0xd3;
                bytes.Slice(read, total).CopyTo(bytes[write..]);
                write += total;
            }
            read += total;
        }
        BinaryPrimitives.WriteUInt32LittleEndian(bytes[4..], (uint)(write - 8));
        input.SetLength(write);
        input.Position = 0;
    }
}
