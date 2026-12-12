/* Convert bounded, chunked PWG Raster pages to PNM files for Pillow. */
#include <cups/raster.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <unistd.h>

int main(int argc, char **argv) {
  if (argc != 3) return 1;
  int fd = open(argv[1], O_RDONLY);
  if (fd < 0) return 1;
  cups_raster_t *raster = cupsRasterOpen(fd, CUPS_RASTER_READ);
  if (!raster) { close(fd); return 1; }

  cups_page_header_t h;
  unsigned page = 0;
  int result = 1;
  while (cupsRasterReadHeader(raster, &h)) {
    page++;
    int rgb = h.cupsColorSpace == CUPS_CSPACE_SRGB || h.cupsColorSpace == CUPS_CSPACE_RGB;
    int gray = h.cupsColorSpace == CUPS_CSPACE_SW || h.cupsColorSpace == CUPS_CSPACE_K || h.cupsColorSpace == CUPS_CSPACE_W;
    unsigned components = rgb ? 3 : 1;
    if (page > 20 || !h.cupsWidth || !h.cupsHeight ||
        (unsigned long long)h.cupsWidth * h.cupsHeight > 16000000 ||
        h.cupsColorOrder != CUPS_ORDER_CHUNKED || (!rgb && !gray) ||
        (h.cupsBitsPerColor != 8 && !(gray && h.cupsBitsPerColor == 1)) ||
        h.cupsBitsPerPixel != h.cupsBitsPerColor * components ||
        h.cupsBytesPerLine < (h.cupsWidth * h.cupsBitsPerPixel + 7) / 8 ||
        h.cupsBytesPerLine > 48000000) goto done;
    char name[1024];
    if (snprintf(name, sizeof(name), "%s/page-%02u.pnm", argv[2], page) >= (int)sizeof(name)) goto done;
    FILE *out = fopen(name, "wb");
    unsigned char *row = malloc(h.cupsBytesPerLine);
    if (!out || !row) { if (out) fclose(out); free(row); goto done; }
    fprintf(out, "P%c\n%u %u\n255\n", rgb ? '6' : '5', h.cupsWidth, h.cupsHeight);
    for (unsigned y = 0; y < h.cupsHeight; y++) {
      if (cupsRasterReadPixels(raster, row, h.cupsBytesPerLine) != h.cupsBytesPerLine) {
        free(row); fclose(out); goto done;
      }
      if (h.cupsBitsPerColor == 1) {
        for (unsigned x = 0; x < h.cupsWidth; x++) {
          int bit = (row[x / 8] >> (7 - x % 8)) & 1;
          fputc((h.cupsColorSpace == CUPS_CSPACE_K ? !bit : bit) ? 255 : 0, out);
        }
      } else {
        if (h.cupsColorSpace == CUPS_CSPACE_K)
          for (unsigned x = 0; x < h.cupsWidth; x++) row[x] = 255 - row[x];
        if (fwrite(row, components, h.cupsWidth, out) != h.cupsWidth) {
          free(row); fclose(out); goto done;
        }
      }
    }
    free(row);
    if (fclose(out)) goto done;
  }
  if (page) result = 0;
done:
  cupsRasterClose(raster);
  close(fd);
  return result;
}
