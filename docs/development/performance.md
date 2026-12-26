# Speed

`npm run perf` measures how fast the pages open. It starts a server of its own
with a project of 10,000 images, 1,000 objects on each of the first three, opens
each page five times and prints the medians with the requests and the bytes:

- **cold**: nothing is cached; **warm**: the page a second time in the same browser;
- **far**: cold, over 20 Mbit/s with 40 ms of delay, as from another site.

A time runs from the start of the navigation until the page can be worked with:
the first thumbnails, the picture with its objects, the first video frame, the
points of the scene. *Next image* is from the press of the button to the picture.

*A frame of a pan* and *of a zoom* are what one costs the page on a picture with 1,000
objects.

Four budgets are checked: the warm image editor in 500 ms, the next image in 100 ms, and
16.7 ms for a frame. A run over them only says so, as a busy machine is slow for reasons of its
own; `npm run perf -- --strict` fails. Compare two versions in one sitting, one
after the other, and look at the load printed above the table. `-- --runs 11`
measures longer.

## 25 December 2026

One script per page, compressed, and kept by the browser until the next upgrade.
Medians of 5 runs on a MacBook, load 4.4 to 4.0, at commit `cd193e6e`.

| Page | Opened | Time | Requests | Received |
|---|---|---|---|---|
| project page | cold | 147 ms | 110 | 1,159 KB |
| project page | warm | 130 ms | 28 | 205 KB |
| project page | far | 973 ms | 110 | 1,159 KB |
| image editor | cold | 244 ms | 117 | 1,504 KB |
| image editor | warm | 164 ms | 33 | 544 KB |
| image editor | far | 1384 ms | 117 | 1,504 KB |
| next image | warm | 40 ms |  |  |
| a frame of a zoom | warm | 4.6 ms |  |  |
| a frame of a pan | warm | 2.3 ms |  |  |
| video editor | cold | 147 ms | 80 | 924 KB |
| video editor | warm | 132 ms | 33 | 87 KB |
| video editor | far | 944 ms | 76 | 917 KB |
| 3D scene | cold | 432 ms | 84 | 3,968 KB |
| 3D scene | warm | 395 ms | 32 | 98 KB |
| 3D scene | far | 1858 ms | 84 | 2,503 KB |
| dashboard | cold | 145 ms | 63 | 636 KB |
| dashboard | warm | 99 ms | 5 | 55 KB |
| dashboard | far | 670 ms | 63 | 636 KB |

The next image is the number that varies most with the load.

The run below is two days older and had another load, so the times are a guide;
requests and bytes do not depend on it.

## 23 December 2026, before bundling

One JavaScript file per module, not compressed, asked for again on every visit.
Medians of 5 runs on the same MacBook, load 2.8 to 6.5.

| Page | Opened | Time | Requests | Received |
|---|---|---|---|---|
| project page | cold | 243 ms | 180 | 2,147 KB |
| project page | warm | 164 ms | 145 | 237 KB |
| project page | far | 1817 ms | 180 | 2,147 KB |
| image editor | cold | 400 ms | 186 | 2,488 KB |
| image editor | warm | 226 ms | 150 | 576 KB |
| image editor | far | 2169 ms | 186 | 2,488 KB |
| next image | warm | 48 ms |  |  |
| video editor | cold | 211 ms | 119 | 1,651 KB |
| video editor | warm | 161 ms | 115 | 90 KB |
| video editor | far | 1451 ms | 119 | 1,646 KB |
| 3D scene | cold | 626 ms | 158 | 9,901 KB |
| 3D scene | warm | 611 ms | 154 | 133 KB |
| 3D scene | far | 5116 ms | 158 | 6,970 KB |
| dashboard | cold | 417 ms | 74 | 6,329 KB |
| dashboard | warm | 299 ms | 49 | 59 KB |
| dashboard | far | 3134 ms | 74 | 6,329 KB |
