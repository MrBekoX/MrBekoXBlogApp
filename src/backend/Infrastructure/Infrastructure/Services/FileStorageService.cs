using BlogApp.Core.Application.Common.Interfaces.Services;
using BlogApp.Infrastructure.Services.Helpers;
using Microsoft.Extensions.Hosting;
using Microsoft.Extensions.Logging;
using ImageMagick;

namespace BlogApp.Infrastructure.Services;

/// <summary>
/// Local file storage servisi implementasyonu
/// </summary>
public class FileStorageService(IHostEnvironment environment, ILogger<FileStorageService> logger) : IFileStorageService
{
    private static readonly HashSet<string> AllowedExtensions = new(StringComparer.OrdinalIgnoreCase)
    {
        ".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp"
    };

    private readonly string _uploadsFolder = InitializeUploadsFolder(environment.ContentRootPath);
    private const string StagingDirectoryName = ".image-processing";

    private static string InitializeUploadsFolder(string contentRootPath)
    {
        var uploadsFolder = Path.Combine(contentRootPath, "uploads");
        if (!Directory.Exists(uploadsFolder))
            Directory.CreateDirectory(uploadsFolder);
        return uploadsFolder;
    }

    public async Task<string> UploadAsync(Stream fileStream, string fileName, string contentType, CancellationToken cancellationToken = default)
    {
        try
        {
            var uniqueFileName = GenerateUniqueFileName(fileName);
            var filePath = Path.Combine(_uploadsFolder, uniqueFileName);

            await using var outputStream = new FileStream(filePath, FileMode.Create);
            await fileStream.CopyToAsync(outputStream, cancellationToken);

            return $"/uploads/{uniqueFileName}";
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Error uploading file {FileName}", fileName);
            throw;
        }
    }

    public async Task<ImageUploadResult> UploadImageAsync(Stream fileStream, string fileName, ImageUploadOptions? options = null, CancellationToken cancellationToken = default)
    {
        options = ImageProcessingSecurity.ValidateOptions(options ?? new ImageUploadOptions());
        using var processing = await ImageProcessingSecurity.EnterAsync(cancellationToken).ConfigureAwait(false);
        var outputFiles = new List<string>();
        var stagedImages = new List<StagedImage>();
        var completed = false;
        try
        {
            // Snapshot and bound the actual bytes inside the process-wide processing gate.
            using var input = await ImageProcessingSecurity.CopyInputAsync(fileStream, cancellationToken).ConfigureAwait(false);
            var contentType = GetContentTypeFromExtension(fileName);
            var validationResult = await FileValidationHelper.ValidateImageAsync(input, fileName, contentType);

            if (!validationResult.IsValid)
                throw ImageProcessingSecurity.InvalidImage(validationResult.ErrorMessage ?? "Invalid image.");

            var (format, container) = contentType switch
            {
                "image/jpeg" => (MagickFormat.Jpeg, ImageContainerMetadata.InspectAndStripJpeg(input, cancellationToken)),
                "image/png" => (MagickFormat.Png, ImageProcessingSecurity.InspectPng(input, cancellationToken)),
                "image/gif" => (MagickFormat.Gif, ImageContainerMetadata.InspectAndStripGif(input, cancellationToken)),
                "image/webp" => (MagickFormat.WebP, ImageProcessingSecurity.InspectWebp(input, cancellationToken)),
                _ => throw ImageProcessingSecurity.InvalidImage("The image type is not supported.")
            };
            ImageProcessingSecurity.ValidatePlannedPixels(container.Width, container.Height, container.Frames, options);
            if (format == MagickFormat.Png)
                ImageProcessingSecurity.RemovePngIccChunks(input, cancellationToken, stripMetadata: true);
            if (format == MagickFormat.WebP)
                ImageContainerMetadata.StripWebpProfiles(input, cancellationToken);

            var animatedPng = format == MagickFormat.Png && container.Animated;
            (MagickImageCollection Images, bool DefaultParticipates) source;
            try
            {
                source = animatedPng
                    ? await FfmpegApngCodec.DecodeAsync(input, container.Width, container.Height, container.Frames,
                        cancellationToken)
                    : (await MagickUploadCodec.ReadAsync(input, format, container, cancellationToken), true);
            }
            catch (MagickCacheErrorException) when (format == MagickFormat.Png && !animatedPng)
            {
                // Some PNG reads temporarily retain two Q16 caches. Preserve the
                // admitted canvas through the bounded, row-streamed decode path.
                source = await FfmpegApngCodec.DecodeAsync(input, container.Width, container.Height, 1,
                    cancellationToken, still: true);
            }
            catch (Exception ex) when (ex is MagickException or EndOfStreamException or InvalidDataException)
            {
                cancellationToken.ThrowIfCancellationRequested();
                throw ImageProcessingSecurity.InvalidImage("The image is malformed or exceeds the supported processing limits.");
            }

            using var images = source.Images;
            ImageProcessingSecurity.ValidateDecodedImage(images, container.Width, container.Height, container.Frames);
            var repeatCount = animatedPng ? images[0].AnimationIterations : container.RepeatCount;
            MagickUploadCodec.PrepareImages(images, (uint)options.MaxWidth, (uint)options.MaxHeight, cancellationToken);
            var width = checked((int)images[0].Width);
            var height = checked((int)images[0].Height);
            ImageProcessingSecurity.ValidatePlannedPixels(width, height, images.Count, options);
            ImageProcessingSecurity.ValidateDecodedImage(images, width, height, container.Frames);
            cancellationToken.ThrowIfCancellationRequested();

            var safeFileName = FileValidationHelper.SanitizeFileName(fileName);
            var baseFileName = Path.GetFileNameWithoutExtension(safeFileName);
            var uniqueId = Guid.NewGuid().ToString("N")[..8];
            var extension = options.ConvertToWebP ? ".webp" : Path.GetExtension(safeFileName);
            var uniqueFileName = $"{baseFileName}_{uniqueId}{extension}";

            // Images klasörünü oluştur (thread-safe: Directory.CreateDirectory doesn't throw if exists)
            var imagesFolder = Path.Combine(_uploadsFolder, "images");
            Directory.CreateDirectory(imagesFolder); // Idempotent - safe for concurrent calls
            var stagingFolder = Path.Combine(_uploadsFolder, StagingDirectoryName);
            Directory.CreateDirectory(stagingFolder);

            var filePath = Path.Combine(imagesFolder, uniqueFileName);
            var stagedPath = StageImage(stagingFolder, filePath, stagedImages, outputFiles);

            var outputFormat = options.ConvertToWebP ? MagickFormat.WebP : format;
            await SaveImagesAsync(images, stagedPath, outputFormat, container.Animated, source.DefaultParticipates,
                repeatCount, options.ConvertToWebP ? options.Quality : null, container.Lossless, cancellationToken);

            var fileInfo = new FileInfo(stagedPath);

            var result = new ImageUploadResult
            {
                Url = $"/uploads/images/{uniqueFileName}",
                Width = width,
                Height = height,
                FileSize = fileInfo.Length,
                ContentType = options.ConvertToWebP ? "image/webp" : GetContentType(extension)
            };

            // Thumbnail oluştur
            if (options.GenerateThumbnail)
            {
                var thumbnailResult = await CreateThumbnailAsync(images, baseFileName, uniqueId, options, imagesFolder,
                    stagingFolder, stagedImages, outputFiles, container.Animated, repeatCount, cancellationToken);
                result.ThumbnailUrl = thumbnailResult;
            }

            foreach (var staged in stagedImages)
            {
                cancellationToken.ThrowIfCancellationRequested();
                File.Move(staged.StagingPath, staged.DestinationPath);
                outputFiles.Add(staged.DestinationPath);
            }
            logger.LogInformation("Image uploaded: {Url}, Size: {Width}x{Height}, FileSize: {FileSize}KB",
                result.Url, result.Width, result.Height, result.FileSize / 1024);

            cancellationToken.ThrowIfCancellationRequested();
            completed = true;
            return result;
        }
        catch (MagickException) when (cancellationToken.IsCancellationRequested)
        {
            throw new OperationCanceledException(cancellationToken);
        }
        catch (MagickException error) when (error is MagickResourceLimitErrorException or MagickCacheErrorException)
        {
            throw ImageProcessingSecurity.InvalidImage("The image processing buffer budget was exceeded.");
        }
        catch (OperationCanceledException) when (cancellationToken.IsCancellationRequested)
        {
            throw;
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Error uploading image {FileName}", fileName);
            throw;
        }
        finally
        {
            if (!completed)
            {
                foreach (var path in outputFiles)
                {
                    try
                    {
                        File.Delete(path);
                    }
                    catch (Exception cleanupError) when (cleanupError is IOException or UnauthorizedAccessException)
                    {
                        logger.LogWarning(cleanupError, "Could not remove incomplete image output {FilePath}", path);
                    }
                }
            }
        }
    }

    private sealed record StagedImage(string StagingPath, string DestinationPath);

    private static string StageImage(string stagingFolder, string destination, List<StagedImage> stagedImages,
        List<string> outputFiles)
    {
        var stagingPath = Path.Combine(stagingFolder, $"{Guid.NewGuid():N}.tmp");
        stagedImages.Add(new StagedImage(stagingPath, destination));
        outputFiles.Add(stagingPath);
        return stagingPath;
    }

    private static async Task SaveImagesAsync(MagickImageCollection images, string path, MagickFormat format,
        bool animated, bool defaultParticipates, uint repeatCount, int? webpQuality, IReadOnlyList<bool>? lossless,
        CancellationToken cancellationToken)
    {
        cancellationToken.ThrowIfCancellationRequested();
        if (animated && format == MagickFormat.WebP)
        {
            await ExactWebpAnimation.WriteAsync(images, path, webpQuality, repeatCount, lossless, cancellationToken);
        }
        else if (animated && format == MagickFormat.Png)
        {
            await FfmpegApngCodec.EncodeAsync(images, path, defaultParticipates, cancellationToken);
        }
        else
        {
            await using var output = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None);
            if (animated && format == MagickFormat.Gif)
                await images.WriteAsync(output, format, cancellationToken);
            else
                await MagickUploadCodec.WriteStillAsync(images[0], output, format,
                    webpQuality ?? (lossless?[0] == true ? 100 : null), cancellationToken);
        }
        cancellationToken.ThrowIfCancellationRequested();
    }

    private static async Task<string> CreateThumbnailAsync(MagickImageCollection images, string baseFileName, string uniqueId,
        ImageUploadOptions options, string folder, string stagingFolder, List<StagedImage> stagedImages, List<string> outputFiles,
        bool animated, uint repeatCount,
        CancellationToken cancellationToken)
    {
        using var thumbnail = MagickUploadCodec.CreateThumbnail(images, (uint)options.ThumbnailWidth,
            (uint)options.ThumbnailHeight, preserveAnimation: options.ConvertToWebP, cancellationToken);
        var extension = options.ConvertToWebP ? ".webp" : ".jpg";
        var thumbnailFileName = $"{baseFileName}_{uniqueId}_thumb{extension}";
        var thumbnailPath = Path.Combine(folder, thumbnailFileName);
        var stagedPath = StageImage(stagingFolder, thumbnailPath, stagedImages, outputFiles);

        await SaveImagesAsync(thumbnail, stagedPath, options.ConvertToWebP ? MagickFormat.WebP : MagickFormat.Jpeg,
            animated && options.ConvertToWebP, defaultParticipates: true, repeatCount,
            options.ConvertToWebP ? options.Quality : null, lossless: null, cancellationToken);

        return $"/uploads/images/{thumbnailFileName}";
    }

    public Task<bool> DeleteAsync(string fileUrl, CancellationToken cancellationToken = default)
    {
        try
        {
            var filePath = ResolveUploadPath(fileUrl);
            if (filePath is null)
            {
                logger.LogWarning("Rejected a file deletion outside the public upload boundary");
                return Task.FromResult(false);
            }

            try
            {
                File.Delete(filePath);
                logger.LogInformation("File deleted: {FilePath}", filePath);
                return Task.FromResult(true);
            }
            catch (FileNotFoundException)
            {
                // Dosya zaten silinmiş - hata değil
                return Task.FromResult(false);
            }
            catch (DirectoryNotFoundException)
            {
                // Parent directory mevcut değil - hata değil
                return Task.FromResult(false);
            }
        }
        catch (Exception ex)
        {
            logger.LogError(ex, "Error deleting media file");
            return Task.FromResult(false);
        }
    }

    public Task<bool> ExistsAsync(string fileUrl, CancellationToken cancellationToken = default)
    {
        var filePath = ResolveUploadPath(fileUrl);
        return Task.FromResult(filePath is not null && File.Exists(filePath));
    }

    private string? ResolveUploadPath(string fileUrl)
    {
        if (string.IsNullOrWhiteSpace(fileUrl))
            return null;

        try
        {
            var root = Path.GetFullPath(_uploadsFolder);
            var location = fileUrl.TrimStart('/').Replace('/', Path.DirectorySeparatorChar);
            var candidate = Path.GetFullPath(Path.Combine(environment.ContentRootPath, location));
            var relative = Path.GetRelativePath(root, candidate);
            if (relative is "." or ".." || Path.IsPathRooted(relative)
                || relative.StartsWith($"..{Path.DirectorySeparatorChar}", StringComparison.Ordinal))
                return null;

            var parts = relative.Split(Path.DirectorySeparatorChar);
            var windows = OperatingSystem.IsWindows();
            var comparison = windows ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal;
            if (string.Equals(parts[0], StagingDirectoryName, comparison))
                return null;
            // Public upload names never use Windows stream separators or aliases
            // formed by trailing spaces and periods.
            if (windows && parts.Any(part => part.Contains(':') || part.EndsWith(' ') || part.EndsWith('.')))
                return null;

            var current = root;
            if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                return null;
            foreach (var part in parts)
            {
                current = Path.Combine(current, part);
                try
                {
                    if ((File.GetAttributes(current) & FileAttributes.ReparsePoint) != 0)
                        return null;
                }
                catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
                {
                    break;
                }
            }
            return candidate;
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException or IOException or UnauthorizedAccessException)
        {
            return null;
        }
    }

    private static string GenerateUniqueFileName(string fileName)
    {
        // GÜVENLİK DÜZELTMESİ: Dosya adını temizleyerek potansiyel zararlı karakterleri kaldır.
        var extension = Path.GetExtension(fileName);

        // Uzantı beyaz listede değilse güvenli varsayılana düş
        if (!AllowedExtensions.Contains(extension))
            extension = ".bin";

        var baseName = Path.GetFileNameWithoutExtension(fileName);

        // Basit sanitizasyon: sadece güvenli karakterlere izin ver
        baseName = new string(baseName.Where(c => char.IsLetterOrDigit(c) || c == '-' || c == '_').ToArray());

        var uniqueId = Guid.NewGuid().ToString("N")[..8];
        return $"{baseName}_{uniqueId}{extension}";
    }

    private static string GetContentType(string extension) => extension.ToLowerInvariant() switch
    {
        ".jpg" or ".jpeg" => "image/jpeg",
        ".png" => "image/png",
        ".gif" => "image/gif",
        ".webp" => "image/webp",
        ".svg" => "image/svg+xml",
        _ => "application/octet-stream"
    };

    private static string GetContentTypeFromExtension(string fileName)
    {
        var extension = Path.GetExtension(fileName);
        return GetContentType(extension);
    }
}
