using System.Buffers.Binary;
using System.IO.Compression;
using System.Reflection;
using System.Text;
using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Core.Domain.Exceptions;
using BlogApp.Infrastructure.Services;
using ImageMagick;
using Microsoft.Extensions.FileProviders;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using Microsoft.Extensions.Logging.Abstractions;
using Xunit;
using static BlogApp.Presentation.Api.Tests.Media.MediaWireFixtures;

namespace BlogApp.Presentation.Api.Tests.Media;

public sealed class ImageProcessingSecurityTests
{
    private const long MaximumInputBytes = 10 * 1024 * 1024;

    [Theory]
    [InlineData(".jpg", "image/jpeg", false)]
    [InlineData(".png", "image/png", false)]
    [InlineData(".gif", "image/gif", false)]
    [InlineData(".webp", "image/webp", false)]
    [InlineData(".jpg", "image/jpeg", true)]
    [InlineData(".png", "image/png", true)]
    [InlineData(".gif", "image/gif", true)]
    [InlineData(".webp", "image/webp", true)]
    public async Task SupportedFormats_PreserveOutputAndThumbnailContracts(
        string extension, string originalContentType, bool convertToWebp)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateStill(extension));

        var result = await fixture.Service.UploadImageAsync(source, "picture" + extension,
            new ImageUploadOptions { ConvertToWebP = convertToWebp });

        Assert.Equal(64, result.Width);
        Assert.Equal(32, result.Height);
        Assert.Equal(convertToWebp ? "image/webp" : originalContentType, result.ContentType);
        Assert.EndsWith(convertToWebp ? ".webp" : extension, result.Url);
        var path = fixture.PathFor(result.Url);
        Assert.Equal(new FileInfo(path).Length, result.FileSize);
        AssertImageFormat(File.ReadAllBytes(path), convertToWebp ? ".webp" : extension);
        using var output = new MagickImage(path);
        Assert.Equal((64u, 32u), (output.Width, output.Height));
        Assert.NotNull(result.ThumbnailUrl);
        var thumbnailPath = fixture.PathFor(result.ThumbnailUrl!);
        AssertImageFormat(File.ReadAllBytes(thumbnailPath), convertToWebp ? ".webp" : ".jpg");
        using var thumbnail = new MagickImage(thumbnailPath);
        Assert.Equal((400u, 300u), (thumbnail.Width, thumbnail.Height));
        Assert.EndsWith(convertToWebp ? ".webp" : ".jpg", result.ThumbnailUrl!);
    }

    [Fact]
    public async Task Resize_PreservesAspectRatioBeforeCreatingCropThumbnail()
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(Png(800, 400, [100, 149, 237, 255]));

        var result = await fixture.Service.UploadImageAsync(source, "wide.png",
            new ImageUploadOptions { MaxWidth = 200, MaxHeight = 200 });

        Assert.Equal(200, result.Width);
        Assert.Equal(100, result.Height);
        using var thumbnail = new MagickImage(fixture.PathFor(result.ThumbnailUrl!));
        Assert.Equal((400u, 300u), (thumbnail.Width, thumbnail.Height));
    }

    [Fact]
    public async Task Upload_PublicUrlResolvesToFileAndMissingPathsRemainAbsent()
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateStill(".png"));

        var result = await fixture.Service.UploadImageAsync(source, "canonical.png",
            new ImageUploadOptions { GenerateThumbnail = false });

        Assert.True(await fixture.Service.ExistsAsync(result.Url));
        Assert.False(await fixture.Service.ExistsAsync("/uploads"));
        Assert.False(await fixture.Service.ExistsAsync("/uploads/images/missing.webp"));
    }

    [Theory]
    [InlineData(8, 6, false)]
    [InlineData(4096, 3072, false)]
    [InlineData(4096, 3072, true)]
    public async Task SixteenBitPng_PreservesPrecisionOrResizesWithinTheCache(int width, int height, bool convert)
    {
        using var fixture = new StorageFixture();
        ushort[] pixel = [1001, 2002, 3003, 4004];
        var bigEndianSamples = new byte[8];
        for (var index = 0; index < pixel.Length; index++)
            BinaryPrimitives.WriteUInt16BigEndian(bigEndianSamples.AsSpan(index * 2), pixel[index]);
        using var source = new MemoryStream(Png(width, height, bigEndianSamples, depth: 16));

        var result = await fixture.Service.UploadImageAsync(source, "precision.png",
            convert
                ? new ImageUploadOptions { GenerateThumbnail = false }
                : new ImageUploadOptions { ConvertToWebP = false, GenerateThumbnail = false, MaxWidth = width, MaxHeight = height });

        var output = File.ReadAllBytes(fixture.PathFor(result.Url));
        if (convert)
        {
            Assert.Equal((1440, 1080), (result.Width, result.Height));
            using var resized = new MagickImage(output, MagickFormat.WebP);
            using var pixels = resized.GetPixels();
            Assert.InRange(pixels.GetPixel(0, 0).GetChannel(3), (ushort)3855, (ushort)4369);
        }
        else
        {
            Assert.Equal((width, height), (result.Width, result.Height));
            Assert.Equal(pixel, ReadFirstPngPixel(output, expectedDepth: 16));
        }
        Assert.Null(result.ThumbnailUrl);
    }

    [Theory]
    [InlineData(true)]
    [InlineData(false)]
    public async Task OpaqueSixteenBitPng_PreservesSamplePrecision(bool grayscale)
    {
        using var fixture = new StorageFixture();
        ushort[] samples = grayscale ? [12345] : [1001, 2002, 3003];
        var bigEndianSamples = new byte[samples.Length * 2];
        for (var index = 0; index < samples.Length; index++)
            BinaryPrimitives.WriteUInt16BigEndian(bigEndianSamples.AsSpan(index * 2), samples[index]);
        using var source = new MemoryStream(Png(8, 6, bigEndianSamples, depth: 16, colorType: grayscale ? (byte)0 : (byte)2));

        var result = await fixture.Service.UploadImageAsync(source, "opaque-precision.png",
            new ImageUploadOptions { ConvertToWebP = false, GenerateThumbnail = false });

        var output = File.ReadAllBytes(fixture.PathFor(result.Url));
        Assert.Equal(16, PngChunks(output)[0].Data[8]);
        using var image = new MagickImage(output, MagickFormat.Png);
        Assert.False(image.HasAlpha);
        using var pixels = image.GetPixels();
        var actual = pixels.GetPixel(0, 0);
        for (uint index = 0; index < samples.Length; index++)
            Assert.Equal(samples[index], actual.GetChannel(index));
    }

    [Fact]
    public async Task NearPixelLimitGif_CoalescesWithoutRetainingTwoSequences()
    {
        using var fixture = new StorageFixture();
        var milliseconds = Enumerable.Range(1, 28).Select(i => (i % 3 + 1) * 100).ToArray();
        using var source = new MemoryStream(Gif(640, 512, milliseconds, transparent: true));

        var result = await fixture.Service.UploadImageAsync(source, "near-limit.gif");

        Assert.Equal((640, 512), (result.Width, result.Height));
        var expected = milliseconds.Select(delay => (double)delay).ToArray();
        Assert.Equal(expected, ReadWebpAnimation(File.ReadAllBytes(fixture.PathFor(result.Url))).Milliseconds);
        Assert.Equal(expected, ReadWebpAnimation(File.ReadAllBytes(fixture.PathFor(result.ThumbnailUrl!))).Milliseconds);
    }

    [Theory]
    [InlineData(".png")]
    [InlineData(".webp")]
    public async Task TransparentInputs_RetainAlphaWhenConvertedToWebp(string extension)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(Still(extension, 16, 16, alpha: true));

        var result = await fixture.Service.UploadImageAsync(source, "alpha" + extension,
            new ImageUploadOptions { GenerateThumbnail = false });

        using var output = new MagickImage(fixture.PathFor(result.Url));
        using var pixels = output.GetPixels();
        Assert.Equal((ushort)0, pixels.GetPixel(0, 0).GetChannel(3));
        Assert.Equal((ushort)(128 * 257), pixels.GetPixel(1, 0).GetChannel(3));
        Assert.Equal(ushort.MaxValue, pixels.GetPixel(15, 15).GetChannel(3));
    }

    [Theory]
    [InlineData(".gif", false)]
    [InlineData(".png", false)]
    [InlineData(".webp", false)]
    [InlineData(".gif", true)]
    [InlineData(".png", true)]
    [InlineData(".webp", true)]
    public async Task AnimatedInputs_PreserveAllFramesAndDurations(string extension, bool convertToWebp)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateAnimation(extension, 3));

        var result = await fixture.Service.UploadImageAsync(source, "animation" + extension,
            new ImageUploadOptions { ConvertToWebP = convertToWebp });

        var output = File.ReadAllBytes(fixture.PathFor(result.Url));
        var outputExtension = convertToWebp ? ".webp" : extension;
        Assert.Equal(new double[] { 100, 200, 300 }, FrameDurations(output, outputExtension));
        if (convertToWebp)
        {
            Assert.Equal(0, ReadWebpAnimation(output).LoopCount);
            var thumbnail = File.ReadAllBytes(fixture.PathFor(result.ThumbnailUrl!));
            Assert.Equal(new double[] { 100, 200, 300 }, FrameDurations(thumbnail, ".webp"));
        }
    }

    [Theory]
    [InlineData(".gif")]
    [InlineData(".png")]
    [InlineData(".webp")]
    public async Task FrameLimit_AcceptsOneHundredFramesWithoutTruncation(string extension)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateAnimation(extension, 100));

        var result = await fixture.Service.UploadImageAsync(source, "allowed" + extension,
            new ImageUploadOptions { GenerateThumbnail = false });

        var output = File.ReadAllBytes(fixture.PathFor(result.Url));
        Assert.Equal(100, ReadWebpAnimation(output).Milliseconds.Length);
    }

    [Theory]
    [InlineData(".gif")]
    [InlineData(".png")]
    [InlineData(".webp")]
    public async Task FrameLimit_RejectsOneHundredAndOneRealFrames(string extension)
    {
        using var fixture = new StorageFixture();
        // All frames are encoder-generated. A forged APNG acTL count alone is not evidence of frame limiting.
        using var source = new MemoryStream(CreateAnimation(extension, 101));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "too-many" + extension));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Theory]
    [InlineData(true, 3)]
    [InlineData(false, 3)]
    [InlineData(false, 100)]
    [InlineData(false, 101)]
    public async Task ApngRootParticipation_CountsTheStoredDefaultFrame(bool animateRootFrame, int storedFrames)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateAnimation(".png", storedFrames, animateRootFrame));
        if (storedFrames > 100)
        {
            var error = await Assert.ThrowsAsync<ValidationException>(() =>
                fixture.Service.UploadImageAsync(source, "default-frame.png",
                    new ImageUploadOptions { GenerateThumbnail = false }));
            Assert.Contains("File", error.Errors.Keys);
            fixture.AssertNoImages();
            return;
        }

        var result = await fixture.Service.UploadImageAsync(source, "default-frame.png",
            new ImageUploadOptions { GenerateThumbnail = false });

        var output = File.ReadAllBytes(fixture.PathFor(result.Url));
        Assert.Equal(storedFrames, ReadWebpAnimation(output).Milliseconds.Length);
    }

    [Fact]
    public async Task OriginalApng_PreservesNonParticipatingDefaultAndPlayback()
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(Apng(4, 4, [0, 1, 7], defaultParticipates: false,
            loopCount: 3, delayDenominator: 240));

        var result = await fixture.Service.UploadImageAsync(source, "separate-default.png",
            new ImageUploadOptions { ConvertToWebP = false, GenerateThumbnail = false });

        var bytes = File.ReadAllBytes(fixture.PathFor(result.Url));
        var output = ReadApng(bytes);
        Assert.Equal(3, output.StoredFrames);
        Assert.False(output.DefaultParticipates);
        Assert.Equal(3, output.LoopCount);
        Assert.Equal(new[] { 1000d / 240, 7000d / 240 }, output.Milliseconds);
        var defaultImage = ReadFirstPngPixel(bytes, expectedDepth: 8);
        Assert.Equal(new ushort[] { 200, 20, 10, 255 }, defaultImage);
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task AnimatedWebp_PreservesSubTenMillisecondAndRepeatedFrames(bool convertToWebp)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(Webp(4, 4, [0, 1, 9, 40], loopCount: 3, repeatPixels: true));

        var result = await fixture.Service.UploadImageAsync(source, "identical-frames.webp",
            new ImageUploadOptions { ConvertToWebP = convertToWebp });

        var output = ReadWebpAnimation(File.ReadAllBytes(fixture.PathFor(result.Url)));
        Assert.Equal(3, output.LoopCount);
        Assert.Equal(new double[] { 0, 1, 9, 40 }, output.Milliseconds);
        if (convertToWebp)
        {
            var thumbnail = ReadWebpAnimation(File.ReadAllBytes(fixture.PathFor(result.ThumbnailUrl!)));
            Assert.Equal(output.LoopCount, thumbnail.LoopCount);
            Assert.Equal(output.Milliseconds, thumbnail.Milliseconds);
        }
    }

    [Fact]
    public async Task OriginalGif_RemovesCommentAndPreservesAlternateFiniteLoop()
    {
        using var fixture = new StorageFixture();
        const string comment = "Benign private comment fixture";
        var input = Gif(4, 4, [100, 200, 300], loopCount: 5, loopExtension: "ANIMEXTS1.0", comment: comment);
        var commentBytes = Encoding.ASCII.GetBytes(comment);
        Assert.True(input.AsSpan().IndexOf(commentBytes) >= 0);
        Assert.Equal(5, ReadGifAnimation(input).LoopCount);
        using var source = new MemoryStream(input);

        var result = await fixture.Service.UploadImageAsync(source, "finite-loop.gif",
            new ImageUploadOptions { ConvertToWebP = false, GenerateThumbnail = false });

        var bytes = File.ReadAllBytes(fixture.PathFor(result.Url));
        var playback = ReadGifAnimation(bytes);
        Assert.Equal("image/gif", result.ContentType);
        Assert.Equal(5, playback.LoopCount);
        Assert.Equal(new double[] { 100, 200, 300 }, playback.Milliseconds);
        Assert.Equal(-1, bytes.AsSpan().IndexOf(commentBytes));
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task AnimatedWebp_CoalescesOffsetReplacementAndBackgroundDisposal(bool convertToWebp)
    {
        using var fixture = new StorageFixture();
        var input = PartialWebp();
        using var donor = new MagickImage(StandaloneWebpFrame(input, 1));
        Assert.Equal((20, 200, 10, 128), Rgba(donor, 0, 0));
        using var source = new MemoryStream(input);

        var result = await fixture.Service.UploadImageAsync(source, "partial-update.webp",
            new ImageUploadOptions { ConvertToWebP = convertToWebp, GenerateThumbnail = false });

        Assert.Equal((4, 4), (result.Width, result.Height));
        var path = fixture.PathFor(result.Url);
        var bytes = File.ReadAllBytes(path);
        var playback = ReadWebpAnimation(bytes);
        Assert.Equal(2, playback.LoopCount);
        Assert.Equal(new double[] { 100, 200, 300 }, playback.Milliseconds);
        foreach (var frame in ReadWebpChunks(bytes).Where(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8)))
            Assert.Equal(new byte[] { 0, 0, 0, 0, 0, 0, 3, 0, 0, 3, 0, 0 }, frame.AsSpan(8, 12).ToArray());

        // Decode stored frame payloads as still images so the assertion does not
        // depend on how an animation reader itself composites the frames.
        using var second = new MagickImage(StandaloneWebpFrame(bytes, 1));
        using var third = new MagickImage(StandaloneWebpFrame(bytes, 2));
        var untouched = Rgba(second, 0, 0);
        var replaced = Rgba(second, 2, 2);
        var updated = Rgba(third, 0, 0);
        Assert.Equal(255, untouched.A);
        Assert.True(untouched.R > untouched.G);
        Assert.Equal(128, replaced.A); // The frame replaces rather than blending with the red background.
        Assert.True(replaced.G > replaced.R);
        Assert.Equal(255, updated.A);
        Assert.True(updated.B > updated.R);
        Assert.Equal(0, Rgba(third, 2, 2).A); // Background disposal clears the previous update.
        if (!convertToWebp)
        {
            Assert.Equal((200, 20, 10, 255), untouched);
            Assert.Equal((20, 200, 10, 128), replaced);
            Assert.Equal((20, 10, 200, 255), updated);
        }

        static (int R, int G, int B, int A) Rgba(IMagickImage<ushort> frame, int x, int y)
        {
            using var pixels = frame.GetPixels();
            var pixel = pixels.GetPixel(x, y);
            int Channel(uint index) => (pixel.GetChannel(index) + 128) / 257;
            return (Channel(0), Channel(1), Channel(2), frame.HasAlpha ? Channel(3) : 255);
        }
    }

    [Fact]
    public async Task ApngDeclaredFrameCount_MustMatchTheRealFrameControls()
    {
        using var fixture = new StorageFixture();
        var bytes = CreateAnimation(".png", 3);
        for (var offset = 8; offset + 12 <= bytes.Length;)
        {
            var length = (int)BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(offset, 4));
            if (bytes.AsSpan(offset + 4, 4).SequenceEqual("acTL"u8))
            {
                BinaryPrimitives.WriteUInt32BigEndian(bytes.AsSpan(offset + 8, 4), 4);
                BinaryPrimitives.WriteUInt32BigEndian(bytes.AsSpan(offset + 8 + length, 4),
                    PngCrc32(bytes.AsSpan(offset + 4, length + 4)));
                break;
            }
            offset += length + 12;
        }
        using var source = new MemoryStream(bytes);

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "count-mismatch.png"));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task AnimatedWebp_RejectsUnsupportedOrderingWithoutReturningTruncatedImage()
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(InterleaveWebpXmp(CreateAnimation(".webp", 3, includeXmp: true)));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "interleaved.webp",
                new ImageUploadOptions { GenerateThumbnail = false }));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task WebpDeclaredContainerEnd_MustCoverAllActualFrameBytes()
    {
        using var fixture = new StorageFixture();
        var bytes = CreateAnimation(".webp", 3);
        var offset = 12;
        while (!bytes.AsSpan(offset, 4).SequenceEqual("ANMF"u8))
        {
            var length = (int)BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(offset + 4, 4));
            offset += 8 + length + (length & 1);
        }
        var firstFrameLength = (int)BinaryPrimitives.ReadUInt32LittleEndian(bytes.AsSpan(offset + 4, 4));
        var declaredEnd = offset + 8 + firstFrameLength + (firstFrameLength & 1);
        BinaryPrimitives.WriteUInt32LittleEndian(bytes.AsSpan(4, 4), (uint)(declaredEnd - 8));
        using var source = new MemoryStream(bytes);

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "trailing-frames.webp"));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task WebpFrames_HiddenInsideUnknownOuterChunk_AreRejected()
    {
        using var fixture = new StorageFixture();
        var chunks = ReadWebpChunks(CreateAnimation(".webp", 3));
        var firstFrame = chunks.FindIndex(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8));
        var nestedFrames = chunks.Where(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8))
            .SelectMany(chunk => chunk).ToArray();
        chunks.RemoveAll(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8));
        chunks.Insert(firstFrame, WebpChunk("JUNK", nestedFrames));
        using var source = new MemoryStream(RebuildWebp(chunks));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "hidden-frames.webp"));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task WebpFramePayload_WithAdditionalNestedFrameChunk_IsRejected()
    {
        using var fixture = new StorageFixture();
        var chunks = ReadWebpChunks(CreateAnimation(".webp", 3));
        var frames = chunks.Where(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8)).ToArray();
        Assert.Equal(3, frames.Length);
        var firstLength = (int)BinaryPrimitives.ReadUInt32LittleEndian(frames[0].AsSpan(4, 4));
        var firstPayload = frames[0].AsSpan(8, firstLength).ToArray();
        var nestedPayload = firstPayload.Concat(frames[1]).ToArray();
        chunks[chunks.IndexOf(frames[0])] = WebpChunk("ANMF", nestedPayload);
        using var source = new MemoryStream(RebuildWebp(chunks));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "nested-frame.webp"));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task CrcValidPng_WithInvalidCompressedData_ProducesDomainValidation()
    {
        using var fixture = new StorageFixture();
        var bytes = CreateStill(".png");
        var changed = false;
        for (var offset = 8; offset + 12 <= bytes.Length;)
        {
            var length = (int)BinaryPrimitives.ReadUInt32BigEndian(bytes.AsSpan(offset, 4));
            if (bytes.AsSpan(offset + 4, 4).SequenceEqual("IDAT"u8))
            {
                Assert.True(length >= 2);
                bytes[offset + 8] = bytes[offset + 9] = 0xff;
                BinaryPrimitives.WriteUInt32BigEndian(bytes.AsSpan(offset + 8 + length, 4),
                    PngCrc32(bytes.AsSpan(offset + 4, length + 4)));
                changed = true;
                break;
            }
            offset += length + 12;
        }
        Assert.True(changed);
        using var source = new MemoryStream(bytes);

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "invalid-compression.png"));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Theory]
    [InlineData(16385, 1)]
    [InlineData(1, 16385)]
    [InlineData(4096, 3073)]
    public async Task CanvasLimits_RejectValidOversizedImagesBeforeSaving(int width, int height)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(Png(width, height, [0, 0, 0, 255]));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "oversized.png",
                new ImageUploadOptions { GenerateThumbnail = false }));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Theory]
    [InlineData(16384, 1)]
    [InlineData(1, 16384)]
    public async Task CanvasLimits_AcceptTheDocumentedInclusiveDimension(int width, int height)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(Png(width, height, [40, 80, 120, 255]));

        var result = await fixture.Service.UploadImageAsync(source, "dimension-limit.png",
            new ImageUploadOptions
            {
                MaxWidth = width, MaxHeight = height, ConvertToWebP = false, GenerateThumbnail = false
            });

        Assert.Equal((width, height), (result.Width, result.Height));
        var header = PngChunks(File.ReadAllBytes(fixture.PathFor(result.Url)))[0].Data;
        Assert.Equal((uint)width, BinaryPrimitives.ReadUInt32BigEndian(header));
        Assert.Equal((uint)height, BinaryPrimitives.ReadUInt32BigEndian(header.AsSpan(4)));
    }

    [Fact]
    public async Task AnimatedPixelBudget_AppliesAcrossOtherwiseAllowedFrames()
    {
        using var fixture = new StorageFixture();
        // Forty-nine 512-square frames exceed 12 Mi pixels while staying under every per-frame/count limit.
        using var source = new MemoryStream(CreateAnimation(".png", 49, width: 512, height: 512));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "aggregate.png",
                new ImageUploadOptions { GenerateThumbnail = false }));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task CombinedOutputBudget_IncludesMainImageAndEveryThumbnailFrame()
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateAnimation(".png", 3));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "combined.png", new ImageUploadOptions
            {
                ThumbnailWidth = 2048, ThumbnailHeight = 2048
            }));

        // The thumbnail alone is exactly 12 Mi pixels; the three main frames exceed the combined budget.
        Assert.Contains("Options", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task ActiveProcessing_EnforcesNativeCapsAndRestoresPreviousLimits()
    {
        const ulong memoryLimit = 128 * 1024 * 1024;
        var initial = ReadNativeLimits();
        var policy = typeof(FileStorageService).Assembly.GetType(
            "BlogApp.Infrastructure.Services.Helpers.ImageProcessingSecurity", throwOnError: true)!;
        var enter = policy.GetMethod("EnterAsync", BindingFlags.NonPublic | BindingFlags.Static)!;
        var pending = (Task)enter.Invoke(null, [CancellationToken.None])!;
        await pending;
        using ((IDisposable)pending.GetType().GetProperty("Result")!.GetValue(pending)!)
        {
            var active = ReadNativeLimits();
            Assert.Equal(Math.Min(initial.Memory, memoryLimit), active.Memory);
            Assert.Equal(Math.Min(initial.Request, memoryLimit), active.Request);
            Assert.Equal(0ul, active.Disk);
            Assert.Equal(Math.Min(initial.Area, 12ul * 1024 * 1024 + 1), active.Area);
            Assert.Equal(Math.Min(initial.Width, 16385ul), active.Width);
            Assert.Equal(Math.Min(initial.Height, 16385ul), active.Height);
            Assert.Equal(Math.Min(initial.Frames, 101ul), active.Frames);
            Assert.Equal(1ul, active.Threads);
        }
        Assert.Equal(initial, ReadNativeLimits());
    }

    [Theory]
    [InlineData(false, false)]
    [InlineData(true, false)]
    [InlineData(false, true)]
    [InlineData(true, true)]
    public async Task TiffSignatures_AreRejectedEvenWithPngFilename(bool bigEndian, bool bigTiff)
    {
        using var fixture = new StorageFixture();
        // Harmless signatures only: no TIFF decoder, encoder, IFD entries or advisory trigger is executed.
        var header = new byte[16];
        header[0] = header[1] = bigEndian ? (byte)'M' : (byte)'I';
        header[bigEndian ? 3 : 2] = bigTiff ? (byte)43 : (byte)42;
        using var source = new MemoryStream(header);

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "forged.png"));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Theory]
    [InlineData("broken.png")]
    [InlineData("broken.jpg")]
    [InlineData("broken.gif")]
    [InlineData("broken.webp")]
    [InlineData("broken.tiff")]
    public async Task MalformedOrUnsupportedInputs_ProduceDomainValidation(string filename)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream([1, 2, 3, 4, 5]);

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, filename));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Theory]
    [InlineData(".png", ".jpg")]
    [InlineData(".jpg", ".gif")]
    [InlineData(".gif", ".webp")]
    [InlineData(".webp", ".png")]
    public async Task Upload_DoesNotAcceptMismatchedExtensionForValidImageBytes(string encodedFormat, string claimedExtension)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateStill(encodedFormat));

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "wrong-format" + claimedExtension));

        Assert.Contains("File", error.Errors.Keys);
        fixture.AssertNoImages();
    }

    [Fact]
    public async Task ActualInputLimit_BoundsAStreamWithDishonestLength()
    {
        using var fixture = new StorageFixture();
        using var source = new CountingReadStream(MaximumInputBytes + 1024);

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "oversized.png"));

        Assert.Contains("File", error.Errors.Keys);
        Assert.Equal(MaximumInputBytes + 1, source.BytesRead);
        fixture.AssertNoImages();
    }

    [Theory]
    [InlineData("quality-low")]
    [InlineData("quality-high")]
    [InlineData("width")]
    [InlineData("height")]
    [InlineData("thumbnail-width")]
    [InlineData("thumbnail-height")]
    [InlineData("output-budget")]
    public async Task InvalidOptions_AreRejectedBeforeReadingTheSource(string invalidOption)
    {
        using var fixture = new StorageFixture();
        using var source = new CountingReadStream(16);
        var options = new ImageUploadOptions();
        switch (invalidOption)
        {
            case "quality-low": options.Quality = -1; break;
            case "quality-high": options.Quality = 101; break;
            case "width": options.MaxWidth = 0; break;
            case "height": options.MaxHeight = 0; break;
            case "thumbnail-width": options.ThumbnailWidth = 0; break;
            case "thumbnail-height": options.ThumbnailHeight = 0; break;
            case "output-budget": options.ThumbnailWidth = options.ThumbnailHeight = 4096; break;
        }

        var error = await Assert.ThrowsAsync<ValidationException>(() =>
            fixture.Service.UploadImageAsync(source, "valid.png", options));

        Assert.Contains("Options", error.Errors.Keys);
        Assert.Equal(0, source.BytesRead);
        fixture.AssertNoImages();
    }

    [Theory]
    [InlineData(0)]
    [InlineData(100)]
    public async Task QualityEndpoints_RemainAccepted(int quality)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateStill(".png"));

        var result = await fixture.Service.UploadImageAsync(source, "quality.png",
            new ImageUploadOptions { Quality = quality, GenerateThumbnail = false });

        Assert.True(File.Exists(fixture.PathFor(result.Url)));
    }

    [Theory]
    [InlineData(false)]
    [InlineData(true)]
    public async Task Metadata_IsStrippedFromSavedOutputs(bool convertToWebp)
    {
        using var fixture = new StorageFixture();
        var png = Png(16, 16, [40, 80, 120, 255], metadata:
        [
            PngIccChunk(CreateBenignIccHeader()),
            PngChunk("eXIf", [73, 73, 42, 0, 8, 0, 0, 0, 0, 0, 0, 0, 0, 0]),
            PngChunk("iTXt", "XML:com.adobe.xmp\0\0\0\0\0<x:xmpmeta xmlns:x=\"adobe:ns:meta/\"/>"u8)
        ]);
        var inputChunks = PngChunks(png);
        Assert.Contains(inputChunks, chunk => chunk.Type == "eXIf");
        Assert.Contains(inputChunks, chunk => chunk.Type == "iTXt");
        Assert.Contains(inputChunks, chunk => chunk.Type == "iCCP");
        using var source = new MemoryStream(png);

        var result = await fixture.Service.UploadImageAsync(source, "metadata.png",
            new ImageUploadOptions { ConvertToWebP = convertToWebp });

        AssertMetadataAbsent(fixture.PathFor(result.Url));
        AssertMetadataAbsent(fixture.PathFor(result.ThumbnailUrl!));
    }

    [Theory]
    [InlineData(".jpg")]
    [InlineData(".png")]
    [InlineData(".webp")]
    public async Task BenignIccProfile_IsRemovedFromEachSupportedContainer(string extension)
    {
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(StillWithIccProfile(extension));

        var result = await fixture.Service.UploadImageAsync(source, "profile" + extension);

        using var output = new MagickImage(fixture.PathFor(result.Url));
        Assert.Equal((8u, 6u), (output.Width, output.Height));
        AssertMetadataAbsent(fixture.PathFor(result.Url));
        AssertMetadataAbsent(fixture.PathFor(result.ThumbnailUrl!));
    }

    [Fact]
    public async Task Processing_RestoresGlobalNativeLimitsAfterSuccessfulUpload()
    {
        var initial = ReadNativeLimits();
        using var fixture = new StorageFixture();
        using var source = new MemoryStream(CreateStill(".png"));

        await fixture.Service.UploadImageAsync(source, "isolated.png",
            new ImageUploadOptions { GenerateThumbnail = false });

        Assert.Equal(initial, ReadNativeLimits());
    }

    [Fact]
    public async Task IoFailures_AreNotConvertedToValidationAndReleaseAdmission()
    {
        var initial = ReadNativeLimits();
        using var fixture = new StorageFixture();
        using var failed = new ThrowingReadStream();

        await Assert.ThrowsAsync<IOException>(() => fixture.Service.UploadImageAsync(failed, "failed.png"));
        fixture.AssertNoImages();
        Assert.Equal(initial, ReadNativeLimits());
        using var valid = new MemoryStream(CreateStill(".png"));
        var result = await fixture.Service.UploadImageAsync(valid, "recovery.png",
            new ImageUploadOptions { GenerateThumbnail = false });
        Assert.True(File.Exists(fixture.PathFor(result.Url)));
    }

    [Fact]
    public async Task ProcessAdmission_IsSharedAcrossServiceInstancesAndCancellableBeforeReading()
    {
        using var first = new StorageFixture();
        using var second = new StorageFixture();
        using var blocked = new BlockingReadStream(CreateStill(".png"));
        using var waiting = new CountingReadStream(16);
        using var cancellation = new CancellationTokenSource();
        var active = first.Service.UploadImageAsync(blocked, "active.png",
            new ImageUploadOptions { GenerateThumbnail = false });
        try
        {
            await blocked.ReadStarted.Task.WaitAsync(TimeSpan.FromSeconds(5));
            var queued = second.Service.UploadImageAsync(waiting, "waiting.png",
                cancellationToken: cancellation.Token);
            cancellation.Cancel();

            await Assert.ThrowsAnyAsync<OperationCanceledException>(() => queued);
            Assert.Equal(0, waiting.BytesRead);
            second.AssertNoImages();
        }
        finally
        {
            blocked.Release.TrySetResult();
            await active;
        }
    }

    [Fact]
    public async Task CancellationAfterSaving_RemovesMainAndThumbnailAndReleasesAdmission()
    {
        using var cancellation = new CancellationTokenSource();
        var logger = new CancelAfterUploadLogger(cancellation);
        using var fixture = new StorageFixture(logger);
        using var source = new MemoryStream(CreateStill(".png"));

        await Assert.ThrowsAnyAsync<OperationCanceledException>(() =>
            fixture.Service.UploadImageAsync(source, "cancel-after-save.png", cancellationToken: cancellation.Token));

        Assert.True(logger.UploadWasLogged);
        fixture.AssertNoImages();
        using var recovery = new MemoryStream(CreateStill(".png"));
        var result = await fixture.Service.UploadImageAsync(recovery, "after-cancel.png",
            new ImageUploadOptions { GenerateThumbnail = false });
        Assert.True(File.Exists(fixture.PathFor(result.Url)));
    }

    private static byte[] CreateStill(string extension) => Still(extension);

    private static byte[] CreateAnimation(string extension, int frameCount,
        bool animateRootFrame = true, bool includeXmp = false, int width = 4, int height = 4) =>
        Animation(extension, frameCount, animateRootFrame, includeXmp, width, height);

    private static double[] FrameDurations(byte[] body, string extension) => extension switch
    {
        ".gif" => ReadGifAnimation(body).Milliseconds,
        ".png" => ReadApng(body).Milliseconds,
        ".webp" => ReadWebpAnimation(body).Milliseconds,
        _ => throw new ArgumentOutOfRangeException(nameof(extension))
    };

    private static void AssertImageFormat(byte[] bytes, string extension)
    {
        Assert.True(extension switch
        {
            ".jpg" => bytes.AsSpan().StartsWith(new byte[] { 0xff, 0xd8, 0xff }),
            ".png" => bytes.AsSpan().StartsWith(new byte[] { 137, 80, 78, 71, 13, 10, 26, 10 }),
            ".gif" => bytes.AsSpan().StartsWith("GIF87a"u8) || bytes.AsSpan().StartsWith("GIF89a"u8),
            ".webp" => bytes.AsSpan().StartsWith("RIFF"u8) && bytes.AsSpan(8).StartsWith("WEBP"u8),
            _ => false
        }, $"Expected encoded {extension} content.");
    }

    private static byte[] InterleaveWebpXmp(byte[] bytes)
    {
        var chunks = ReadWebpChunks(bytes);
        var metadata = Assert.Single(chunks, chunk => chunk.AsSpan(0, 4).SequenceEqual("XMP "u8));
        chunks.Remove(metadata);
        var firstFrame = chunks.FindIndex(chunk => chunk.AsSpan(0, 4).SequenceEqual("ANMF"u8));
        Assert.True(firstFrame >= 0);
        chunks.Insert(firstFrame + 1, metadata);
        return RebuildWebp(chunks);
    }

    private static void AssertMetadataAbsent(string path)
    {
        var bytes = File.ReadAllBytes(path);
        switch (Path.GetExtension(path))
        {
            case ".png":
                Assert.DoesNotContain(PngChunks(bytes), chunk => chunk.Type is "iCCP" or "eXIf" ||
                    chunk.Data.AsSpan().StartsWith("XML:com.adobe.xmp\0"u8));
                break;
            case ".webp":
                Assert.DoesNotContain(ReadWebpChunks(bytes), chunk => chunk.AsSpan(0, 4).SequenceEqual("ICCP"u8) ||
                    chunk.AsSpan(0, 4).SequenceEqual("EXIF"u8) || chunk.AsSpan(0, 4).SequenceEqual("XMP "u8));
                break;
            case ".jpg":
                Assert.Equal(-1, bytes.AsSpan().IndexOf("ICC_PROFILE\0"u8));
                Assert.Equal(-1, bytes.AsSpan().IndexOf("Exif\0\0"u8));
                Assert.Equal(-1, bytes.AsSpan().IndexOf("http://ns.adobe.com/xap/1.0/\0"u8));
                break;
            default:
                throw new InvalidDataException("Unexpected encoding in metadata test.");
        }
    }

    private static byte[] StillWithIccProfile(string extension)
    {
        var profile = CreateBenignIccHeader();
        if (extension == ".png")
            return Png(8, 6, [40, 80, 120, 255], metadata: [PngIccChunk(profile)]);
        var pixels = Still(extension, 8, 6);
        if (extension == ".jpg")
        {
            using var jpeg = new MemoryStream();
            Span<byte> length = stackalloc byte[2];
            BinaryPrimitives.WriteUInt16BigEndian(length, (ushort)(profile.Length + 16));
            jpeg.Write(pixels.AsSpan(0, 2));
            jpeg.Write(new byte[] { 0xff, 0xe2 });
            jpeg.Write(length);
            jpeg.Write("ICC_PROFILE\0\x01\x01"u8);
            jpeg.Write(profile);
            jpeg.Write(pixels.AsSpan(2));
            return jpeg.ToArray();
        }

        var chunks = ReadWebpChunks(pixels);
        chunks.RemoveAll(chunk => chunk.AsSpan(0, 4).SequenceEqual("VP8X"u8));
        chunks.Insert(0, WebpChunk("ICCP", profile));
        chunks.Insert(0, WebpChunk("VP8X", [0x20, 0, 0, 0, 7, 0, 0, 5, 0, 0]));
        return RebuildWebp(chunks);
    }

    private static byte[] PngIccChunk(byte[] profile)
    {
        using var chunk = new MemoryStream();
        chunk.Write("TestProfile\0\0"u8);
        using (var compressor = new ZLibStream(chunk, CompressionLevel.Fastest, leaveOpen: true))
            compressor.Write(profile);
        return PngChunk("iCCP", chunk.ToArray());
    }

    private static byte[] CreateBenignIccHeader()
    {
        var data = new byte[132];
        BinaryPrimitives.WriteUInt32BigEndian(data, (uint)data.Length);
        data[8] = 4;
        Encoding.ASCII.GetBytes("mntr").CopyTo(data, 12);
        Encoding.ASCII.GetBytes("RGB ").CopyTo(data, 16);
        Encoding.ASCII.GetBytes("XYZ ").CopyTo(data, 20);
        Encoding.ASCII.GetBytes("acsp").CopyTo(data, 36);
        return data;
    }

    private static (ulong Memory, ulong Request, ulong Disk, ulong Area, ulong Width, ulong Height, ulong Frames, ulong Threads)
        ReadNativeLimits() => (ResourceLimits.Memory, ResourceLimits.MaxMemoryRequest, ResourceLimits.Disk,
            ResourceLimits.Area, ResourceLimits.Width, ResourceLimits.Height, ResourceLimits.ListLength, ResourceLimits.Thread);

    private sealed class StorageFixture : IDisposable
    {
        private readonly string root = Path.Combine(AppContext.BaseDirectory, "image-security-tests", Guid.NewGuid().ToString("N"));
        public FileStorageService Service { get; }
        public StorageFixture(ILogger<FileStorageService>? logger = null) =>
            Service = new FileStorageService(new TestEnvironment(root), logger ?? NullLogger<FileStorageService>.Instance);
        public string PathFor(string url) => Path.Combine(root, url.TrimStart('/').Replace('/', Path.DirectorySeparatorChar));
        public void AssertNoImages() => Assert.Empty(Directory.EnumerateFiles(root, "*", SearchOption.AllDirectories));
        public void Dispose() { if (Directory.Exists(root)) Directory.Delete(root, recursive: true); }
    }

    private sealed class TestEnvironment(string root) : IHostEnvironment
    {
        public string EnvironmentName { get; set; } = "Testing";
        public string ApplicationName { get; set; } = nameof(ImageProcessingSecurityTests);
        public string ContentRootPath { get; set; } = root;
        public IFileProvider ContentRootFileProvider { get; set; } = new NullFileProvider();
    }

    private sealed class CancelAfterUploadLogger(CancellationTokenSource cancellation) : ILogger<FileStorageService>
    {
        public bool UploadWasLogged { get; private set; }
        public IDisposable? BeginScope<TState>(TState state) where TState : notnull => null;
        public bool IsEnabled(LogLevel logLevel) => true;
        public void Log<TState>(LogLevel logLevel, EventId eventId, TState state, Exception? exception,
            Func<TState, Exception?, string> formatter)
        {
            if (!formatter(state, exception).StartsWith("Image uploaded:", StringComparison.Ordinal)) return;
            UploadWasLogged = true;
            cancellation.Cancel();
        }
    }

    private class CountingReadStream(long actualLength) : Stream
    {
        public long BytesRead { get; private set; }
        public override bool CanRead => true;
        public override bool CanSeek => false;
        public override bool CanWrite => false;
        public override long Length => 1; // The security boundary must measure the actual bytes.
        public override long Position { get => BytesRead; set => throw new NotSupportedException(); }
        public override int Read(byte[] buffer, int offset, int count) => Read(buffer.AsSpan(offset, count));
        public override int Read(Span<byte> buffer)
        {
            var count = (int)Math.Min(buffer.Length, actualLength - BytesRead);
            buffer[..count].Clear();
            BytesRead += count;
            return count;
        }
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            cancellationToken.ThrowIfCancellationRequested();
            return ValueTask.FromResult(Read(buffer.Span));
        }
        public override void Flush() => throw new NotSupportedException();
        public override long Seek(long offset, SeekOrigin origin) => throw new NotSupportedException();
        public override void SetLength(long value) => throw new NotSupportedException();
        public override void Write(byte[] buffer, int offset, int count) => throw new NotSupportedException();
    }

    private sealed class ThrowingReadStream() : CountingReadStream(1)
    {
        public override ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default) =>
            ValueTask.FromException<int>(new IOException("Intentional source read failure."));
    }

    private sealed class BlockingReadStream(byte[] data) : MemoryStream(data)
    {
        public TaskCompletionSource ReadStarted { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public TaskCompletionSource Release { get; } = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public override async ValueTask<int> ReadAsync(Memory<byte> buffer, CancellationToken cancellationToken = default)
        {
            ReadStarted.TrySetResult();
            await Release.Task.WaitAsync(cancellationToken);
            return await base.ReadAsync(buffer, cancellationToken);
        }
    }
}
