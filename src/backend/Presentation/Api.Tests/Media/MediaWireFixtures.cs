using System.Buffers.Binary;
using System.IO.Compression;
using System.Text;
using ImageMagick;
using Xunit;

namespace BlogApp.Presentation.Api.Tests.Media;

internal static class MediaWireFixtures
{
    private static readonly byte[] PngSignature = [137, 80, 78, 71, 13, 10, 26, 10];
    private static readonly byte[][] Colors =
        [[200, 20, 10, 255], [20, 200, 10, 255], [20, 10, 200, 255], [100, 100, 10, 255]];

    internal static byte[] Still(string extension, int width = 64, int height = 32, bool alpha = false)
    {
        var png = Png(width, height, [30, 100, 180, 255],
            firstPixels: alpha ? [[255, 0, 0, 0], [0, 255, 0, 128]] : null);
        return extension switch
        {
            ".png" => png,
            ".gif" => Gif(width, height, [0]),
            ".jpg" => Encode(png, MagickFormat.Jpeg),
            ".webp" => Encode(png, MagickFormat.WebP, losslessWebp: true),
            _ => throw new ArgumentOutOfRangeException(nameof(extension))
        };
    }

    internal static byte[] Animation(string extension, int frameCount, bool animateRootFrame = true,
        bool includeXmp = false, int width = 4, int height = 4)
    {
        var milliseconds = Enumerable.Range(0, frameCount).Select(index => (index % 3 + 1) * 100).ToArray();
        return extension switch
        {
            ".gif" => Gif(width, height, milliseconds),
            ".png" => Apng(width, height, milliseconds, animateRootFrame),
            ".webp" => Webp(width, height, milliseconds, includeXmp: includeXmp),
            _ => throw new ArgumentOutOfRangeException(nameof(extension))
        };
    }

    internal static byte[] Png(int width, int height, byte[] color, byte depth = 8,
        byte[][]? firstPixels = null, IEnumerable<byte[]>? metadata = null, byte colorType = 6)
    {
        using var output = new MemoryStream();
        output.Write(PngSignature);
        output.Write(PngHeader(width, height, depth, colorType));
        if (metadata is not null)
            foreach (var chunk in metadata) output.Write(chunk);
        output.Write(PngChunk("IDAT", PngPixels(width, height, color, firstPixels)));
        output.Write(PngChunk("IEND", []));
        return output.ToArray();
    }

    internal static byte[] Apng(int width, int height, IReadOnlyList<int> delayNumerators,
        bool defaultParticipates = true, int loopCount = 0, ushort delayDenominator = 1000)
    {
        using var output = new MemoryStream();
        output.Write(PngSignature);
        output.Write(PngHeader(width, height, 8));
        var animation = new byte[8];
        BinaryPrimitives.WriteUInt32BigEndian(animation, (uint)(delayNumerators.Count - (defaultParticipates ? 0 : 1)));
        BinaryPrimitives.WriteUInt32BigEndian(animation.AsSpan(4), (uint)loopCount);
        output.Write(PngChunk("acTL", animation));

        uint sequence = 0;
        for (var index = 0; index < delayNumerators.Count; index++)
        {
            var data = PngPixels(width, height, Colors[index % Colors.Length]);
            if (index > 0 || defaultParticipates)
            {
                var frame = new byte[26];
                BinaryPrimitives.WriteUInt32BigEndian(frame, sequence++);
                BinaryPrimitives.WriteUInt32BigEndian(frame.AsSpan(4), (uint)width);
                BinaryPrimitives.WriteUInt32BigEndian(frame.AsSpan(8), (uint)height);
                BinaryPrimitives.WriteUInt16BigEndian(frame.AsSpan(20), (ushort)delayNumerators[index]);
                BinaryPrimitives.WriteUInt16BigEndian(frame.AsSpan(22), delayDenominator);
                output.Write(PngChunk("fcTL", frame));
            }

            if (index == 0)
            {
                output.Write(PngChunk("IDAT", data));
                continue;
            }
            var payload = new byte[data.Length + 4];
            BinaryPrimitives.WriteUInt32BigEndian(payload, sequence++);
            data.CopyTo(payload, 4);
            output.Write(PngChunk("fdAT", payload));
        }
        output.Write(PngChunk("IEND", []));
        return output.ToArray();
    }

    internal static byte[] PngChunk(string type, ReadOnlySpan<byte> payload)
    {
        var chunk = new byte[12 + payload.Length];
        BinaryPrimitives.WriteUInt32BigEndian(chunk, (uint)payload.Length);
        Encoding.ASCII.GetBytes(type).CopyTo(chunk, 4);
        payload.CopyTo(chunk.AsSpan(8));
        BinaryPrimitives.WriteUInt32BigEndian(chunk.AsSpan(8 + payload.Length), PngCrc32(chunk.AsSpan(4, 4 + payload.Length)));
        return chunk;
    }

    internal static uint PngCrc32(ReadOnlySpan<byte> bytes)
    {
        var crc = uint.MaxValue;
        foreach (var value in bytes)
        {
            crc ^= value;
            for (var bit = 0; bit < 8; bit++)
                crc = (crc >> 1) ^ ((crc & 1) == 0 ? 0 : 0xedb88320u);
        }
        return ~crc;
    }

    internal static List<(string Type, byte[] Data)> PngChunks(byte[] bytes)
    {
        Assert.True(bytes.AsSpan().StartsWith(PngSignature));
        var chunks = new List<(string, byte[])>();
        var offset = PngSignature.Length;
        while (offset < bytes.Length)
        {
            var length = checked((int)BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(offset, 4)));
            var type = Encoding.ASCII.GetString(bytes.AsSpan(offset + 4, 4));
            Assert.Equal(BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(offset + 8 + length, 4)),
                PngCrc32(bytes.AsSpan(offset + 4, 4 + length)));
            chunks.Add((type, bytes.AsSpan(offset + 8, length).ToArray()));
            offset += length + 12;
        }
        Assert.Equal("IEND", chunks[^1].Item1);
        return chunks;
    }

    internal static ushort[] ReadFirstPngPixel(byte[] bytes, byte expectedDepth)
    {
        var chunks = PngChunks(bytes);
        var header = chunks[0].Data;
        Assert.Equal(expectedDepth, header[8]);
        Assert.Equal(6, header[9]); // Truecolor with alpha.
        using var idat = new MemoryStream(chunks.Where(chunk => chunk.Type == "IDAT").SelectMany(chunk => chunk.Data).ToArray());
        using var inflate = new ZLibStream(idat, CompressionMode.Decompress);
        Assert.InRange(inflate.ReadByte(), 0, 4);
        // On the first pixel of the first row, every PNG filter uses zero neighbors.
        var samples = new byte[expectedDepth / 2];
        inflate.ReadExactly(samples);
        return Enumerable.Range(0, 4).Select(index => expectedDepth == 16
            ? BinaryPrimitives.ReadUInt16BigEndian(samples.AsSpan(index * 2)) : (ushort)samples[index]).ToArray();
    }

    internal static (int StoredFrames, bool DefaultParticipates, int LoopCount, double[] Milliseconds) ReadApng(byte[] bytes)
    {
        var chunks = PngChunks(bytes);
        var controls = chunks.Where(chunk => chunk.Type == "fcTL").ToArray();
        var animation = Assert.Single(chunks, chunk => chunk.Type == "acTL").Data;
        Assert.Equal((uint)controls.Length, BinaryPrimitives.ReadUInt32BigEndian(animation));
        var rootParticipates = chunks.FindIndex(chunk => chunk.Type == "fcTL") < chunks.FindIndex(chunk => chunk.Type == "IDAT");
        return (controls.Length + (rootParticipates ? 0 : 1), rootParticipates,
            (int)BinaryPrimitives.ReadUInt32BigEndian(animation.AsSpan(4)), controls.Select(frame =>
        {
            var numerator = BinaryPrimitives.ReadUInt16BigEndian(frame.Data.AsSpan(20));
            var denominator = BinaryPrimitives.ReadUInt16BigEndian(frame.Data.AsSpan(22));
            return numerator * 1000d / (denominator == 0 ? 100 : denominator);
        }).ToArray());
    }

    internal static byte[] Webp(int width, int height, IReadOnlyList<int> milliseconds,
        int loopCount = 0, bool repeatPixels = false, bool includeXmp = false)
    {
        var header = new byte[10];
        header[0] = (byte)(2 | (includeXmp ? 4 : 0));
        WriteUInt24(header.AsSpan(4), width - 1);
        WriteUInt24(header.AsSpan(7), height - 1);
        var anim = new byte[6];
        BinaryPrimitives.WriteUInt16LittleEndian(anim.AsSpan(4), (ushort)loopCount);
        var chunks = new List<byte[]> { WebpChunk("VP8X", header), WebpChunk("ANIM", anim) };
        var pixels = Colors.Select(color => ReadWebpChunks(Encode(Png(width, height, color), MagickFormat.WebP))
            .Where(chunk => chunk.AsSpan(0, 4).SequenceEqual("VP8 "u8) || chunk.AsSpan(0, 4).SequenceEqual("VP8L"u8))
            .Single()).ToArray();
        for (var index = 0; index < milliseconds.Count; index++)
        {
            var encoded = pixels[repeatPixels ? 0 : index % pixels.Length];
            var frame = new byte[16 + encoded.Length];
            WriteUInt24(frame.AsSpan(6), width - 1);
            WriteUInt24(frame.AsSpan(9), height - 1);
            WriteUInt24(frame.AsSpan(12), milliseconds[index]);
            frame[15] = 2; // Each frame replaces the canvas without blending.
            encoded.CopyTo(frame, 16);
            chunks.Add(WebpChunk("ANMF", frame));
        }
        if (includeXmp)
            chunks.Add(WebpChunk("XMP ", "<x:xmpmeta xmlns:x=\"adobe:ns:meta/\"/>"u8.ToArray()));
        return RebuildWebp(chunks);
    }

    internal static List<byte[]> ReadWebpChunks(byte[] bytes)
    {
        Assert.True(bytes.AsSpan(0, 4).SequenceEqual("RIFF"u8));
        Assert.True(bytes.AsSpan(8, 4).SequenceEqual("WEBP"u8));
        Assert.Equal((uint)(bytes.Length - 8), BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(4)));
        var chunks = new List<byte[]>();
        for (var offset = 12; offset < bytes.Length;)
        {
            var length = checked((int)BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(offset + 4, 4)));
            var total = 8 + length + (length & 1);
            chunks.Add(bytes.AsSpan(offset, total).ToArray());
            offset += total;
        }
        return chunks;
    }

    internal static (int LoopCount, double[] Milliseconds) ReadWebpAnimation(byte[] bytes)
    {
        var chunks = ReadWebpChunks(bytes);
        var animation = Assert.Single(chunks, chunk => chunk.AsSpan(0, 4).SequenceEqual("ANIM"u8));
        var loopCount = BinaryPrimitives.ReadUInt16LittleEndian(animation.AsSpan(12));
        return (loopCount, chunks.Where(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8)).Select(frame =>
            (double)(frame[20] | frame[21] << 8 | frame[22] << 16)).ToArray());
    }

    internal static byte[] PartialWebp()
    {
        // The second frame replaces the bottom-right quarter with transparent green.
        // The third updates the opposite corner after that quarter is cleared.
        return RebuildWebp([
            WebpChunk("VP8X", [0x12, 0, 0, 0, 3, 0, 0, 3, 0, 0]),
            WebpChunk("ANIM", [0, 0, 0, 0, 2, 0]),
            Frame(4, 0, 100, [200, 20, 10, 255], dispose: false),
            Frame(2, 2, 200, [20, 200, 10, 128], dispose: true),
            Frame(2, 0, 300, [20, 10, 200, 255], dispose: false)
        ]);

        static byte[] Frame(int dimension, int offset, int milliseconds, byte[] color, bool dispose)
        {
            var still = Encode(Png(dimension, dimension, color), MagickFormat.WebP, losslessWebp: true);
            var pixels = Assert.Single(ReadWebpChunks(still), chunk => chunk.AsSpan(0, 4).SequenceEqual("VP8L"u8));
            var frame = new byte[16 + pixels.Length];
            WriteUInt24(frame, offset / 2);
            WriteUInt24(frame.AsSpan(3), offset / 2);
            WriteUInt24(frame.AsSpan(6), dimension - 1);
            WriteUInt24(frame.AsSpan(9), dimension - 1);
            WriteUInt24(frame.AsSpan(12), milliseconds);
            frame[15] = dispose ? (byte)3 : (byte)2;
            pixels.CopyTo(frame, 16);
            return WebpChunk("ANMF", frame);
        }
    }

    internal static byte[] StandaloneWebpFrame(byte[] animation, int index)
    {
        var frame = ReadWebpChunks(animation).Where(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8)).ElementAt(index);
        var pixelChunks = frame.AsSpan(24, checked((int)BinaryPrimitives.ReadUInt32LittleEndian(frame.AsSpan(4))) - 16).ToArray();
        if (!pixelChunks.AsSpan().StartsWith("ALPH"u8))
            return RebuildWebp([pixelChunks]);

        var extended = new byte[10];
        extended[0] = 0x10;
        frame.AsSpan(14, 6).CopyTo(extended.AsSpan(4));
        return RebuildWebp([WebpChunk("VP8X", extended), pixelChunks]);
    }

    internal static byte[] WebpChunk(string type, byte[] payload)
    {
        var bytes = new byte[8 + payload.Length + (payload.Length & 1)];
        Encoding.ASCII.GetBytes(type).CopyTo(bytes, 0);
        BinaryPrimitives.WriteUInt32LittleEndian(bytes.AsSpan(4), (uint)payload.Length);
        payload.CopyTo(bytes, 8);
        return bytes;
    }

    internal static byte[] RebuildWebp(IEnumerable<byte[]> chunks)
    {
        using var output = new MemoryStream();
        output.Write("RIFF\0\0\0\0WEBP"u8);
        foreach (var chunk in chunks) output.Write(chunk);
        var bytes = output.ToArray();
        BinaryPrimitives.WriteUInt32LittleEndian(bytes.AsSpan(4), (uint)(bytes.Length - 8));
        return bytes;
    }

    internal static (int? LoopCount, double[] Milliseconds) ReadGifAnimation(byte[] bytes)
    {
        Assert.True(bytes.AsSpan().StartsWith("GIF87a"u8) || bytes.AsSpan().StartsWith("GIF89a"u8));
        var offset = 13 + PaletteSize(bytes[10]);
        var durations = new List<double>();
        int? loopCount = null;
        var delay = 0;
        while (offset < bytes.Length)
        {
            switch (bytes[offset++])
            {
                case 0x21:
                    var label = bytes[offset++];
                    if (label == 0xf9)
                        delay = BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(offset + 2)) * 10;
                    if (label == 0xff && bytes[offset] == 11)
                    {
                        var name = bytes.AsSpan(offset + 1, 11);
                        if (name.SequenceEqual("NETSCAPE2.0"u8) || name.SequenceEqual("ANIMEXTS1.0"u8))
                        {
                            Assert.Equal(3, bytes[offset + 12]);
                            Assert.Equal(1, bytes[offset + 13]);
                            loopCount = BinaryPrimitives.ReadUInt16LittleEndian(bytes.AsSpan(offset + 14));
                        }
                    }
                    SkipBlocks();
                    break;
                case 0x2c:
                    var packed = bytes[offset + 8];
                    offset += 10 + PaletteSize(packed);
                    SkipBlocks();
                    durations.Add(delay);
                    delay = 0;
                    break;
                case 0x3b:
                    return (loopCount, durations.ToArray());
                default:
                    throw new InvalidDataException("Invalid GIF block in saved output.");
            }
        }
        throw new InvalidDataException("Saved GIF is missing its trailer.");

        void SkipBlocks()
        {
            while (true)
            {
                var size = bytes[offset++];
                if (size == 0) return;
                offset += size;
            }
        }
    }

    internal static byte[] Gif(int width, int height, IReadOnlyList<int> milliseconds,
        ushort loopCount = 0, string loopExtension = "NETSCAPE2.0", string? comment = null, bool transparent = false)
    {
        using var output = new MemoryStream();
        using var binary = new BinaryWriter(output, Encoding.ASCII, leaveOpen: true);
        binary.Write("GIF89a"u8);
        binary.Write((ushort)width);
        binary.Write((ushort)height);
        binary.Write(new byte[] { 0xf1, 0, 0 });
        foreach (var color in Colors) binary.Write(color.AsSpan(0, 3));
        binary.Write(new byte[] { 0x21, 0xff, 0x0b });
        binary.Write(Encoding.ASCII.GetBytes(loopExtension));
        binary.Write(new byte[] { 3, 1 });
        binary.Write(loopCount);
        binary.Write((byte)0);
        if (comment is not null)
        {
            var message = Encoding.ASCII.GetBytes(comment);
            binary.Write(new byte[] { 0x21, 0xfe, checked((byte)message.Length) });
            binary.Write(message);
            binary.Write((byte)0);
        }
        for (var frame = 0; frame < milliseconds.Count; frame++)
        {
            binary.Write(new byte[] { 0x21, 0xf9, 4, transparent ? (byte)9 : (byte)4 });
            binary.Write((ushort)(milliseconds[frame] / 10));
            binary.Write(new byte[] { 0, 0, 0x2c });
            binary.Write(0u);
            binary.Write((ushort)width);
            binary.Write((ushort)height);
            binary.Write(new byte[] { 0, 2 });

            // Reset after each pixel so the LZW code width stays at three bits.
            var pixels = width * height;
            var codes = new byte[(pixels * 6 + 3 + 7) / 8];
            var bitOffset = 0;
            for (var pixel = 0; pixel < pixels; pixel++)
            {
                WriteCode(4);
                WriteCode(frame % Colors.Length);
            }
            WriteCode(5);
            for (var offset = 0; offset < codes.Length; offset += 255)
            {
                var length = Math.Min(255, codes.Length - offset);
                binary.Write((byte)length);
                binary.Write(codes.AsSpan(offset, length));
            }
            binary.Write((byte)0);

            void WriteCode(int value)
            {
                for (var bit = 0; bit < 3; bit++, bitOffset++)
                    codes[bitOffset / 8] |= (byte)(((value >> bit) & 1) << (bitOffset % 8));
            }
        }
        binary.Write((byte)0x3b);
        return output.ToArray();
    }

    private static int PaletteSize(byte packed) => (packed & 0x80) == 0 ? 0 : 3 * (2 << (packed & 7));

    private static byte[] PngHeader(int width, int height, byte depth, byte colorType = 6)
    {
        var header = new byte[13];
        BinaryPrimitives.WriteUInt32BigEndian(header, (uint)width);
        BinaryPrimitives.WriteUInt32BigEndian(header.AsSpan(4), (uint)height);
        header[8] = depth;
        header[9] = colorType;
        return PngChunk("IHDR", header);
    }

    private static byte[] PngPixels(int width, int height, byte[] pixel, byte[][]? firstPixels = null)
    {
        var row = new byte[1 + width * pixel.Length];
        for (var x = 0; x < width; x++) pixel.CopyTo(row, 1 + x * pixel.Length);
        using var output = new MemoryStream();
        using (var compress = new ZLibStream(output, CompressionLevel.Fastest, leaveOpen: true))
        {
            var first = row.ToArray();
            if (firstPixels is not null)
                for (var x = 0; x < firstPixels.Length; x++) firstPixels[x].CopyTo(first, 1 + x * pixel.Length);
            compress.Write(first);
            for (var y = 1; y < height; y++) compress.Write(row);
        }
        return output.ToArray();
    }

    private static byte[] Encode(byte[] png, MagickFormat format, bool losslessWebp = false)
    {
        using var image = new MagickImage(png);
        if (losslessWebp)
            image.Settings.SetDefine(MagickFormat.WebP, "lossless", "true");
        return image.ToByteArray(format);
    }

    private static void WriteUInt24(Span<byte> bytes, int value)
    {
        bytes[0] = (byte)value;
        bytes[1] = (byte)(value >> 8);
        bytes[2] = (byte)(value >> 16);
    }
}
