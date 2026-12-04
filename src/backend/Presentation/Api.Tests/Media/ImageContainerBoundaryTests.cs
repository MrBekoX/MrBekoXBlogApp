using System.Buffers.Binary;
using System.Reflection;
using BlogApp.Core.Domain.Exceptions;
using BlogApp.Infrastructure.Services;
using Xunit;
using static BlogApp.Presentation.Api.Tests.Media.MediaWireFixtures;

namespace BlogApp.Presentation.Api.Tests.Media;

public sealed class ImageContainerBoundaryTests
{
    [Fact]
    public void PngIccEnvelopes_AreRemovedBeforeAnyProfileDecompression()
    {
        var png = Png(2, 2, [10, 20, 30, 90]);
        byte[] opaqueProfileData = [112, 0, 0, 1, 2, 3];
        var chunk = PngChunk("iCCP", opaqueProfileData);

        using var input = new MemoryStream();
        input.Write(png.AsSpan(0, png.Length - 12));
        input.Write(chunk);
        input.Write(chunk);
        input.Write(png.AsSpan(png.Length - 12));
        input.Position = 0;

        var policy = typeof(FileStorageService).Assembly.GetType(
            "BlogApp.Infrastructure.Services.Helpers.ImageProcessingSecurity", throwOnError: true)!;
        Assert.Equal(1, policy.GetMethod("CountPngFrames", BindingFlags.NonPublic | BindingFlags.Static)!
            .Invoke(null, [input, CancellationToken.None]));
        policy.GetMethod("RemovePngIccChunks", BindingFlags.NonPublic | BindingFlags.Static)!
            .Invoke(null, [input, CancellationToken.None, false]);

        var normalized = input.ToArray();
        Assert.Equal(png, normalized);
        Assert.Equal(new ushort[] { 10, 20, 30, 90 }, ReadFirstPngPixel(normalized, expectedDepth: 8));
        Assert.DoesNotContain(PngChunks(normalized), chunk => chunk.Type == "iCCP");
    }

    [Theory]
    [InlineData((byte)'0')]
    [InlineData((byte)0)]
    [InlineData((byte)255)]
    public void PngEnvelope_RejectsNonLetterChunkTypesBeforeDecoderResynchronization(byte invalidType)
    {
        var png = Png(2, 2, [0, 0, 0, 255]);

        // Insert a bounded envelope before IEND. Its type is invalid even when
        // its opaque payload happens to contain familiar frame-control names.
        byte[] payload = "fcTLfdAT"u8.ToArray();
        var chunk = new byte[12 + payload.Length];
        BinaryPrimitives.WriteUInt32BigEndian(chunk, (uint)payload.Length);
        chunk[4] = invalidType;
        chunk[5] = (byte)'B';
        chunk[6] = (byte)'A';
        chunk[7] = (byte)'D';
        payload.CopyTo(chunk, 8);

        using var input = new MemoryStream();
        input.Write(png.AsSpan(0, png.Length - 12));
        input.Write(chunk);
        input.Write(png.AsSpan(png.Length - 12));
        input.Position = 0;

        var policy = typeof(FileStorageService).Assembly.GetType(
            "BlogApp.Infrastructure.Services.Helpers.ImageProcessingSecurity", throwOnError: true)!;
        var count = policy.GetMethod("CountPngFrames", BindingFlags.NonPublic | BindingFlags.Static)!;
        var rejected = Assert.Throws<TargetInvocationException>(() =>
            count.Invoke(null, [input, CancellationToken.None]));
        Assert.IsType<ValidationException>(rejected.InnerException);
    }
}
