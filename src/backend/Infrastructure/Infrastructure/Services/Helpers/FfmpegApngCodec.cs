using System.Buffers.Binary;
using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.Runtime.InteropServices;
using ImageMagick;

namespace BlogApp.Infrastructure.Services.Helpers;

/// <summary>Decodes APNG in an isolated subprocess and writes PNG animation envelopes from coalesced frames.</summary>
internal static class FfmpegApngCodec
{
    private const uint Ihdr = 0x49484452;
    private const uint Plte = 0x504C5445;
    private const uint Idat = 0x49444154;
    private const uint Iend = 0x49454E44;
    private const uint Trns = 0x74524E53;
    private const uint Actl = 0x6163544C;
    private const uint Fctl = 0x6663544C;
    private const uint Fdat = 0x66644154;
    private const int MaximumChunks = 16_384;
    private const int MaximumDiagnosticsBytes = 16 * 1024;
    private const int MaximumRawImportBytes = 128 * 1024;
    private static readonly TimeSpan DecoderTimeout = TimeSpan.FromSeconds(30);
    private static readonly byte[] Signature = [137, 80, 78, 71, 13, 10, 26, 10];
    private static readonly uint[] CrcTable = CreateCrcTable();

    internal static async Task<(MagickImageCollection Images, bool DefaultParticipates)> DecodeAsync(
        MemoryStream input, int width, int height, int expectedFrames, CancellationToken cancellationToken, bool still = false)
    {
        var layout = ReadLayout(input, width, height, expectedFrames, cancellationToken, still);
        var executable = Environment.GetEnvironmentVariable("BLOGAPP_FFMPEG_PATH");
        if (string.IsNullOrWhiteSpace(executable) || !Path.IsPathFullyQualified(executable) || !File.Exists(executable))
            throw new InvalidOperationException("APNG processing requires a trusted FFmpeg executable configured in BLOGAPP_FFMPEG_PATH.");

        var inputBytes = input.GetBuffer();
        cancellationToken.ThrowIfCancellationRequested();
        var images = new MagickImageCollection();
        try
        {
            var temporaryDirectory = Directory.CreateTempSubdirectory("blogapp-apng-");
            var inputPath = Path.Combine(temporaryDirectory.FullName, "input.png");
            try
            {
                await using (var source = File.Create(inputPath))
                    await WriteSourcePngAsync(source, inputBytes, layout, omitAnimation: false, cancellationToken, wrapStill: still);

                if (!layout.DefaultParticipates)
                {
                    // The APNG demuxer emits the animation sequence, not a separate compatibility image.
                    using var stillPng = new MemoryStream((int)input.Length);
                    await WriteSourcePngAsync(stillPng, inputBytes, layout, omitAnimation: true, cancellationToken);
                    stillPng.Position = 0;
                    var defaultImage = new MagickImage();
                    try
                    {
                        await defaultImage.ReadAsync(stillPng, MagickFormat.Png, cancellationToken);
                        if (defaultImage.Width != width || defaultImage.Height != height)
                            throw ImageProcessingSecurity.InvalidImage("The APNG default image has unexpected dimensions.");
                        defaultImage.AnimationDelay = 0;
                        defaultImage.AnimationTicksPerSecond = 100;
                        defaultImage.AnimationIterations = layout.Plays;
                        images.Add(defaultImage);
                    }
                    catch
                    {
                        defaultImage.Dispose();
                        throw;
                    }
                }

                await ReadAnimationAsync(executable, inputPath, images, layout, width, height, cancellationToken);
                return (images, layout.DefaultParticipates);
            }
            finally
            {
                File.Delete(inputPath);
                temporaryDirectory.Delete();
            }
        }
        catch
        {
            images.Dispose();
            throw;
        }
    }

    internal static async Task EncodeAsync(
        MagickImageCollection images, string outputPath, bool defaultParticipates, CancellationToken cancellationToken)
    {
        var animationStart = defaultParticipates ? 0 : 1;
        if (images.Count <= animationStart || images.Count > ImageProcessingSecurity.MaximumFrames)
            throw ImageProcessingSecurity.InvalidImage("Invalid APNG output frame count.");

        var width = images[0].Width;
        var height = images[0].Height;
        var canvasPixels = ImageProcessingSecurity.ValidateSize(checked((int)width), checked((int)height));
        if ((long)canvasPixels * images.Count > ImageProcessingSecurity.MaximumCanvasPixels ||
            images.Any(frame => frame.Width != width || frame.Height != height))
            throw ImageProcessingSecurity.InvalidImage("Invalid APNG output canvas.");

        var depth = images.Any(frame => frame.Depth > 8) ? (byte)16 : (byte)8;
        var pngFormat = depth == 16 ? MagickFormat.Png64 : MagickFormat.Png32;
        var pngHeader = new byte[13];
        BinaryPrimitives.WriteUInt32BigEndian(pngHeader, width);
        BinaryPrimitives.WriteUInt32BigEndian(pngHeader.AsSpan(4), height);
        pngHeader[8] = depth;
        pngHeader[9] = 6; // RGBA

        var animationControl = new byte[8];
        BinaryPrimitives.WriteUInt32BigEndian(animationControl, (uint)(images.Count - animationStart));
        BinaryPrimitives.WriteUInt32BigEndian(animationControl.AsSpan(4), images[animationStart].AnimationIterations);
        var temporaryDirectory = Directory.CreateTempSubdirectory("blogapp-apng-");
        var framePath = Path.Combine(temporaryDirectory.FullName, "frame.png");
        try
        {
            await using var framePng = new FileStream(framePath, FileMode.CreateNew, FileAccess.ReadWrite,
                FileShare.None, bufferSize: 64 * 1024, FileOptions.Asynchronous);
            await using var output = new FileStream(outputPath, FileMode.CreateNew, FileAccess.Write,
                FileShare.None, bufferSize: 64 * 1024, FileOptions.Asynchronous);
            await output.WriteAsync(Signature, cancellationToken);
            await WriteChunkAsync(output, Ihdr, pngHeader, cancellationToken);
            await WriteChunkAsync(output, Actl, animationControl, cancellationToken);

            var dataBuffer = new byte[64 * 1024];
            uint sequence = 0;
            for (var index = 0; index < images.Count; index++)
            {
                cancellationToken.ThrowIfCancellationRequested();
                var frame = images[index];
                if (index >= animationStart)
                    await WriteChunkAsync(output, Fctl, CreateFrameControl(frame, sequence++), cancellationToken);

                framePng.SetLength(0);
                framePng.Position = 0;
                frame.Settings.Interlace = Interlace.NoInterlace;
                await frame.WriteAsync(framePng, pngFormat, cancellationToken);
                framePng.Position = 0;
                sequence = await WriteFrameDataAsync(output, framePng, pngHeader, dataBuffer,
                    first: index == 0, sequence, cancellationToken);
            }

            await WriteChunkAsync(output, Iend, ReadOnlyMemory<byte>.Empty, cancellationToken);
        }
        finally
        {
            File.Delete(framePath);
            temporaryDirectory.Delete();
        }
    }

    private static async Task ReadAnimationAsync(string executable, string inputPath, MagickImageCollection images,
        Layout layout, int width, int height, CancellationToken cancellationToken)
    {
        var workingDirectory = Path.GetDirectoryName(inputPath)!;
        var start = new ProcessStartInfo(executable)
        {
            UseShellExecute = false,
            CreateNoWindow = true,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            WorkingDirectory = workingDirectory,
        };
        start.Environment.Clear();
        if (OperatingSystem.IsWindows() && Environment.GetEnvironmentVariable("SystemRoot") is { } systemRoot)
            start.Environment["SystemRoot"] = systemRoot;
        start.Environment["TMPDIR"] = workingDirectory;
        start.Environment["TEMP"] = workingDirectory;
        start.Environment["TMP"] = workingDirectory;
        string[] arguments =
        [
            "-hide_banner", "-nostdin", "-loglevel", "error", "-xerror", "-max_alloc",
            ImageProcessingSecurity.MaximumActiveBufferBytes.ToString(CultureInfo.InvariantCulture),
            "-filter_threads", "1", "-threads", "1", "-max_pixels",
            ImageProcessingSecurity.MaximumCanvasPixels.ToString(CultureInfo.InvariantCulture),
            "-protocol_whitelist", "file,pipe", "-f", "apng", "-ignore_loop", "1", "-i", inputPath,
            "-map", "0:v:0", "-an", "-sn", "-dn", "-threads", "1", "-fps_mode", "passthrough",
            "-frames:v", (layout.Timings.Count + 1).ToString(CultureInfo.InvariantCulture),
            "-c:v", "rawvideo", "-pix_fmt", BitConverter.IsLittleEndian ? "rgba64le" : "rgba64be",
            "-f", "rawvideo", "pipe:1",
        ];
        foreach (var argument in arguments)
            start.ArgumentList.Add(argument);

        using var stop = CancellationTokenSource.CreateLinkedTokenSource(cancellationToken);
        stop.CancelAfter(DecoderTimeout);
        stop.Token.ThrowIfCancellationRequested();
        using var process = new Process { StartInfo = start };
        try
        {
            if (!process.Start())
                throw new InvalidOperationException("Could not start the configured APNG decoder.");
        }
        catch (Win32Exception ex)
        {
            throw new InvalidOperationException("Could not start the configured APNG decoder.", ex);
        }

        var stderr = DrainDiagnosticsAsync(process.StandardError.BaseStream, stop);
        var stdout = ReadFramesAsync(process.StandardOutput.BaseStream, images, layout, width, height, stop.Token);
        try
        {
            // An anonymous pipe may not interrupt an in-flight native read on cancellation.
            // Cancel the wait itself so the finally block can terminate the subprocess.
            await stdout.WaitAsync(stop.Token);
            await process.WaitForExitAsync(stop.Token);
            await stderr.WaitAsync(stop.Token);
            stop.Token.ThrowIfCancellationRequested();
            if (process.ExitCode != 0)
                throw ImageProcessingSecurity.InvalidImage("The APNG could not be decoded.");
        }
        catch (EndOfStreamException)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (stop.IsCancellationRequested)
                throw ImageProcessingSecurity.InvalidImage("The APNG exceeded the decoder time or diagnostic limit.");
            throw ImageProcessingSecurity.InvalidImage("The APNG decoder returned fewer frames than validated.");
        }
        catch (OperationCanceledException) when (!cancellationToken.IsCancellationRequested)
        {
            throw ImageProcessingSecurity.InvalidImage("The APNG exceeded the decoder time or diagnostic limit.");
        }
        finally
        {
            stop.Cancel();
            try
            {
                if (!process.HasExited)
                {
                    try { process.Kill(entireProcessTree: true); }
                    catch (InvalidOperationException) when (process.HasExited) { }
                    await process.WaitForExitAsync().WaitAsync(TimeSpan.FromSeconds(5));
                }
            }
            finally
            {
                // Release the reader even if process termination fails. A
                // caller must not dispose frames while the reader owns them.
                ClosePipe(process.StandardOutput.BaseStream);
                ClosePipe(process.StandardError.BaseStream);
                await Task.WhenAll(stdout, stderr).ConfigureAwait(ConfigureAwaitOptions.SuppressThrowing);
            }
        }
    }

    private static void ClosePipe(Stream pipe)
    {
        try { pipe.Dispose(); }
        catch (IOException) { }
    }

    private static async Task ReadFramesAsync(Stream stream, MagickImageCollection images, Layout layout,
        int width, int height, CancellationToken cancellationToken)
    {
        var rowBytes = checked(width * 8);
        var rowsPerImport = Math.Min(height, MaximumRawImportBytes / rowBytes);
        var rawStrip = new byte[checked(rowBytes * rowsPerImport)];
        foreach (var timing in layout.Timings)
        {
            cancellationToken.ThrowIfCancellationRequested();
            var image = new MagickImage(MagickColors.Transparent, 1, 1);
            try
            {
                // Establish the RGBA cache traits in a tiny canvas before
                // extending it, avoiding a second full-size color cache.
                image.Extent((uint)width, (uint)height);
                // FFmpeg emits native-endian RGBA16. Import whole-row strips
                // without retaining another full frame in managed memory.
                for (var row = 0; row < height; row += rowsPerImport)
                {
                    var count = Math.Min(rowsPerImport, height - row);
                    var strip = rawStrip.AsMemory(0, rowBytes * count);
                    await stream.ReadExactlyAsync(strip, cancellationToken);
                    var settings = new PixelImportSettings(0, row, (uint)width, (uint)count, StorageType.Quantum, PixelMapping.RGBA);
                    image.ImportPixels(MemoryMarshal.Cast<byte, ushort>(strip.Span), settings);
                }
                image.Depth = layout.Depth == 16 ? 16u : 8u;
                image.AnimationDelay = timing.Numerator;
                image.AnimationTicksPerSecond = timing.Denominator;
                image.AnimationIterations = layout.Plays;
                images.Add(image);
            }
            catch
            {
                image.Dispose();
                throw;
            }
        }

        if (await stream.ReadAsync(rawStrip.AsMemory(0, 1), cancellationToken) != 0)
            throw ImageProcessingSecurity.InvalidImage("The APNG decoder returned more frames than validated.");
    }

    private static async Task DrainDiagnosticsAsync(Stream stream, CancellationTokenSource stop)
    {
        var buffer = new byte[4096];
        var total = 0;
        int read;
        while ((read = await stream.ReadAsync(buffer.AsMemory(0,
            Math.Min(buffer.Length, MaximumDiagnosticsBytes - total + 1)), stop.Token)) != 0)
        {
            total += read;
            if (total > MaximumDiagnosticsBytes)
            {
                stop.Cancel();
                return;
            }
        }
    }

    private static Layout ReadLayout(MemoryStream input, int width, int height, int expectedFrames,
        CancellationToken cancellationToken, bool still)
    {
        var pixels = ImageProcessingSecurity.ValidateSize(width, height);
        if (input.Length > ImageProcessingSecurity.MaximumInputBytes || expectedFrames is < 1 or > ImageProcessingSecurity.MaximumFrames ||
            (long)pixels * expectedFrames > ImageProcessingSecurity.MaximumCanvasPixels)
            throw ImageProcessingSecurity.InvalidImage("The APNG exceeds the upload limits.");

        var bytes = input.GetBuffer().AsSpan(0, checked((int)input.Length));
        if (!bytes.StartsWith(Signature))
            throw ImageProcessingSecurity.InvalidImage("Invalid APNG signature.");

        // The upload validator checks the whole source envelope, dimensions and frame-data ordering.
        // Strip all ancillary metadata except transparency and APNG controls before any codec sees it.
        var chunks = new List<Chunk>();
        var timings = new List<FrameTiming>();
        uint declaredFrames = 0, plays = 0, sequence = 0;
        bool? defaultParticipates = null;
        byte depth = 0;
        var chunksRead = 0;
        for (var offset = Signature.Length; offset < bytes.Length;)
        {
            cancellationToken.ThrowIfCancellationRequested();
            if (++chunksRead > MaximumChunks || bytes.Length - offset < 12)
                throw ImageProcessingSecurity.InvalidImage("Invalid APNG chunk envelope.");
            var length = BinaryPrimitives.ReadUInt32BigEndian(bytes[offset..]);
            if (length > bytes.Length - offset - 12)
                throw ImageProcessingSecurity.InvalidImage("Truncated APNG chunk.");
            var typeAndData = bytes.Slice(offset + 4, checked((int)length + 4));
            var expectedCrc = BinaryPrimitives.ReadUInt32BigEndian(bytes[(offset + 8 + (int)length)..]);
            if (~UpdateCrc(uint.MaxValue, typeAndData) != expectedCrc)
                throw ImageProcessingSecurity.InvalidImage("Invalid APNG chunk checksum.");

            var type = BinaryPrimitives.ReadUInt32BigEndian(typeAndData);
            var data = typeAndData[4..];
            var chunkSize = (int)length + 12;
            if (type is Ihdr or Plte or Idat or Iend or Trns or Actl or Fctl or Fdat)
                chunks.Add(new Chunk(type, offset, chunkSize));
            else if ((typeAndData[0] & 0x20) == 0)
                throw ImageProcessingSecurity.InvalidImage("Unsupported critical APNG chunk.");

            switch (type)
            {
                case Ihdr when chunksRead == 1 && length == 13 &&
                    BinaryPrimitives.ReadUInt32BigEndian(data) == width && BinaryPrimitives.ReadUInt32BigEndian(data[4..]) == height:
                    depth = data[8];
                    break;
                case Actl when !still && length == 8 && declaredFrames == 0 &&
                    BinaryPrimitives.ReadUInt32BigEndian(data) is > 0 and <= ImageProcessingSecurity.MaximumFrames:
                    declaredFrames = BinaryPrimitives.ReadUInt32BigEndian(data);
                    plays = BinaryPrimitives.ReadUInt32BigEndian(data[4..]);
                    break;
                case Fctl when length == 26 && timings.Count < declaredFrames &&
                    data[24] <= 2 && data[25] <= 1 && CheckSequence(data, sequence++):
                    var denominator = BinaryPrimitives.ReadUInt16BigEndian(data[22..]);
                    timings.Add(new FrameTiming(BinaryPrimitives.ReadUInt16BigEndian(data[20..]), denominator == 0 ? 100 : denominator));
                    break;
                case Fdat when !still && length >= 4 && CheckSequence(data, sequence++):
                    break;
                case Idat:
                    defaultParticipates ??= timings.Count > 0;
                    break;
                case Iend when still && length == 0 && offset + chunkSize == bytes.Length && depth != 0 &&
                    expectedFrames == 1 && defaultParticipates == false:
                    return new Layout(depth, 1, true, [new FrameTiming(0, 100)], chunks);
                case Iend when length == 0 && offset + chunkSize == bytes.Length && depth != 0 &&
                    defaultParticipates is { } participates && timings.Count > 0 && timings.Count == declaredFrames &&
                    timings.Count + (participates ? 0 : 1) == expectedFrames:
                    return new Layout(depth, plays, participates, timings, chunks);
                case Plte or Trns:
                    break;
                case Ihdr or Actl or Fctl or Fdat or Iend:
                    throw ImageProcessingSecurity.InvalidImage("Invalid APNG animation controls.");
            }

            offset += chunkSize;
        }

        throw ImageProcessingSecurity.InvalidImage("Incomplete APNG image.");
    }

    private static bool CheckSequence(ReadOnlySpan<byte> data, uint sequence) =>
        BinaryPrimitives.ReadUInt32BigEndian(data) == sequence;

    private static async Task WriteSourcePngAsync(Stream output, byte[] bytes, Layout layout, bool omitAnimation,
        CancellationToken cancellationToken, bool wrapStill = false)
    {
        await output.WriteAsync(Signature, cancellationToken);
        foreach (var chunk in layout.Chunks)
        {
            if (!omitAnimation || chunk.Type is not (Actl or Fctl or Fdat))
                await output.WriteAsync(bytes.AsMemory(chunk.Offset, chunk.Size), cancellationToken);
            if (wrapStill && chunk.Type == Ihdr)
            {
                // Use the same dedicated APNG-only decoder for one validated still frame.
                await WriteChunkAsync(output, Actl, new byte[] { 0, 0, 0, 1, 0, 0, 0, 1 }, cancellationToken);
                var control = new byte[26];
                bytes.AsSpan(chunk.Offset + 8, 8).CopyTo(control.AsSpan(4));
                BinaryPrimitives.WriteUInt16BigEndian(control.AsSpan(22), 100);
                await WriteChunkAsync(output, Fctl, control, cancellationToken);
            }
        }
    }

    private static byte[] CreateFrameControl(IMagickImage<ushort> frame, uint sequence)
    {
        if (frame.AnimationDelay > ushort.MaxValue || frame.AnimationTicksPerSecond is < 1 or > ushort.MaxValue)
            throw ImageProcessingSecurity.InvalidImage("The APNG frame delay is out of range.");

        var data = new byte[26];
        BinaryPrimitives.WriteUInt32BigEndian(data, sequence);
        BinaryPrimitives.WriteUInt32BigEndian(data.AsSpan(4), frame.Width);
        BinaryPrimitives.WriteUInt32BigEndian(data.AsSpan(8), frame.Height);
        BinaryPrimitives.WriteUInt16BigEndian(data.AsSpan(20), (ushort)frame.AnimationDelay);
        BinaryPrimitives.WriteUInt16BigEndian(data.AsSpan(22), (ushort)frame.AnimationTicksPerSecond);
        // Full coalesced canvases replace the previous frame, including its alpha channel.
        return data;
    }

    private static async Task<uint> WriteFrameDataAsync(Stream output, FileStream source, byte[] expectedHeader,
        byte[] buffer, bool first, uint sequence, CancellationToken cancellationToken)
    {
        var signature = new byte[Signature.Length];
        await source.ReadExactlyAsync(signature, cancellationToken);
        if (!signature.AsSpan().SequenceEqual(Signature))
            throw ImageProcessingSecurity.InvalidImage("The APNG frame encoder did not return a PNG.");

        var header = new byte[8];
        var sequenceBytes = new byte[4];
        var firstChunk = true;
        var foundData = false;
        while (source.Position < source.Length)
        {
            await source.ReadExactlyAsync(header, cancellationToken);
            var length = BinaryPrimitives.ReadUInt32BigEndian(header);
            var type = BinaryPrimitives.ReadUInt32BigEndian(header.AsSpan(4));
            if (length > source.Length - source.Position - 4)
                throw ImageProcessingSecurity.InvalidImage("The APNG frame encoder returned a truncated PNG.");

            if (firstChunk)
            {
                if (type != Ihdr || length != expectedHeader.Length)
                    throw ImageProcessingSecurity.InvalidImage("The APNG frame encoder returned an invalid PNG header.");
                await source.ReadExactlyAsync(buffer.AsMemory(0, (int)length), cancellationToken);
                if (!buffer.AsSpan(0, (int)length).SequenceEqual(expectedHeader))
                    throw ImageProcessingSecurity.InvalidImage("The APNG frame encoder changed the canvas or pixel format.");
                source.Position += 4; // Header CRC
                firstChunk = false;
                continue;
            }

            if (type == Iend && length == 0 && foundData)
                return sequence;
            if (type != Idat)
            {
                source.Position += length + 4;
                continue;
            }

            foundData = true;
            BinaryPrimitives.WriteUInt32BigEndian(header, first ? length : checked(length + 4));
            BinaryPrimitives.WriteUInt32BigEndian(header.AsSpan(4), first ? Idat : Fdat);
            await output.WriteAsync(header, cancellationToken);
            var crc = UpdateCrc(uint.MaxValue, header.AsSpan(4));
            if (!first)
            {
                BinaryPrimitives.WriteUInt32BigEndian(sequenceBytes, sequence++);
                await output.WriteAsync(sequenceBytes, cancellationToken);
                crc = UpdateCrc(crc, sequenceBytes);
            }

            for (var remaining = (long)length; remaining > 0;)
            {
                var size = (int)Math.Min(remaining, buffer.Length);
                await source.ReadExactlyAsync(buffer.AsMemory(0, size), cancellationToken);
                crc = UpdateCrc(crc, buffer.AsSpan(0, size));
                await output.WriteAsync(buffer.AsMemory(0, size), cancellationToken);
                remaining -= size;
            }

            source.Position += 4; // Source data CRC
            BinaryPrimitives.WriteUInt32BigEndian(sequenceBytes, ~crc);
            await output.WriteAsync(sequenceBytes, cancellationToken);
        }

        throw ImageProcessingSecurity.InvalidImage("The APNG frame encoder returned an incomplete PNG.");
    }

    private static async Task WriteChunkAsync(Stream output, uint type, ReadOnlyMemory<byte> data,
        CancellationToken cancellationToken)
    {
        var header = new byte[8];
        BinaryPrimitives.WriteUInt32BigEndian(header, (uint)data.Length);
        BinaryPrimitives.WriteUInt32BigEndian(header.AsSpan(4), type);
        var crc = UpdateCrc(UpdateCrc(uint.MaxValue, header.AsSpan(4)), data.Span);
        await output.WriteAsync(header, cancellationToken);
        await output.WriteAsync(data, cancellationToken);
        BinaryPrimitives.WriteUInt32BigEndian(header, ~crc);
        await output.WriteAsync(header.AsMemory(0, 4), cancellationToken);
    }

    private static uint UpdateCrc(uint crc, ReadOnlySpan<byte> data)
    {
        foreach (var value in data)
            crc = (crc >> 8) ^ CrcTable[(crc ^ value) & 0xff];
        return crc;
    }

    private static uint[] CreateCrcTable()
    {
        var table = new uint[256];
        for (uint index = 0; index < table.Length; index++)
        {
            var value = index;
            for (var bit = 0; bit < 8; bit++)
                value = (value >> 1) ^ ((value & 1) == 0 ? 0u : 0xedb88320u);
            table[index] = value;
        }
        return table;
    }

    private readonly record struct Chunk(uint Type, int Offset, int Size);
    private readonly record struct FrameTiming(ushort Numerator, int Denominator);
    private sealed record Layout(byte Depth, uint Plays, bool DefaultParticipates, IReadOnlyList<FrameTiming> Timings,
        IReadOnlyList<Chunk> Chunks);
}
