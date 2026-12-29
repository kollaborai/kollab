// Photos from the phone app are made smaller before they are sent (#2167).
// A phone sends a whole message to the computer in one piece of at most 8 MiB (MAX_BODY in phone_link.py), and a picture grows by a
// third on the way. So 6 MB is the most that fits, and a camera photo is often larger.
const MOST_BYTES = 6_000_000;
const LONG_SIDE = 2048;
const SMALL_BYTES = 1_000_000;

/** The file to send for a picture that was chosen on a phone. Throws the sentence to show when it cannot be sent. */
export async function phonePhoto(file: File): Promise<File> {
  // A redrawn GIF would stop moving. A picture this browser cannot open goes as it is: the computer may know the format.
  const picture = file.type === "image/gif" ? file : await smaller(file).catch(() => file);
  if (picture.size > MOST_BYTES) throw new Error("This picture is too large to send. Choose one under 6 MB.");
  return picture;
}

async function smaller(file: File): Promise<File> {
  const photo = await createImageBitmap(file, { imageOrientation: "from-image" });
  try {
    const scale = Math.min(1, LONG_SIDE / Math.max(photo.width, photo.height));
    if (scale === 1 && file.size <= SMALL_BYTES) return file;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(photo.width * scale);
    canvas.height = Math.round(photo.height * scale);
    const drawing = canvas.getContext("2d")!;
    drawing.fillStyle = "#fff"; // JPEG has no transparency; without this it turns black
    drawing.fillRect(0, 0, canvas.width, canvas.height);
    drawing.drawImage(photo, 0, 0, canvas.width, canvas.height);
    const jpeg = await new Promise<Blob | null>((done) => canvas.toBlob(done, "image/jpeg", 0.85));
    if (!jpeg || jpeg.size >= file.size) return file;
    return new File([jpeg], `${file.name.replace(/\.[^.]*$/, "")}.jpg`, { type: "image/jpeg", lastModified: file.lastModified });
  } finally {
    photo.close();
  }
}
