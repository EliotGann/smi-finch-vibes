const LARGEST = 2500, SMALLEST_QUALITY = 0.6, TOO_BIG = 2_300_000;

// Reads a photo from a phone or a camera, turns it upright (the EXIF orientation), shrinks it and gives it back as base64 JPEG.
// Nothing leaves the browser here: the copy that is kept is the shrunk one, without the EXIF data (place, time, camera).
export async function shrink(file) {
  const name = (file.name || '').toLowerCase();
  if (/hei[cf]/.test(file.type) || /\.hei[cf]$/.test(name)) {
    throw Error('This is a HEIC photo, which a browser cannot read. On the phone set the camera to “Most compatible”, or share the photo as JPEG, then choose it again.');
  }
  if (file.type && !/^image\/(jpeg|png)$/.test(file.type)) throw Error(`Only JPEG and PNG photos can be used, not ${file.type}.`);
  let bitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch (err) {
    throw Error('This file could not be read as a picture. Choose a JPEG or PNG photo.');
  }
  const from = [bitmap.width, bitmap.height];
  const factor = Math.min(1, LARGEST / Math.max(bitmap.width, bitmap.height));
  const width = Math.round(bitmap.width * factor), height = Math.round(bitmap.height * factor);
  const canvas = document.createElement('canvas');
  canvas.width = width;
  canvas.height = height;
  const context = canvas.getContext('2d');
  context.fillStyle = '#fff';
  context.fillRect(0, 0, width, height);
  context.drawImage(bitmap, 0, 0, width, height);
  bitmap.close?.();
  let blob, quality = 0.9;
  do {
    blob = await new Promise((resolve) => canvas.toBlob(resolve, 'image/jpeg', quality));
    quality -= 0.1;
  } while (blob && blob.size > TOO_BIG && quality > SMALLEST_QUALITY);
  if (!blob) throw Error('The photo could not be shrunk.');
  if (blob.size > TOO_BIG) throw Error('This photo is still too large after shrinking. Choose a simpler picture.');
  const data = await new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => resolve(reader.result.slice(reader.result.indexOf(',') + 1));
    reader.onerror = () => reject(Error('The photo could not be read.'));
    reader.readAsDataURL(blob);
  });
  return { data, blob, width, height, from };
}

// The next name after the one before: 'Film 4' gives 'Film 5', 'B07' gives 'B08'.
export function following(name) {
  const found = /^(.*?)(\d+)(\D*)$/.exec(name || '');
  return found ? `${found[1]}${String(Number(found[2]) + 1).padStart(found[2].length, '0')}${found[3]}` : '';
}

export const EMPTY = { length: null, width: null, kind: '', mirrored: false, a: null, b: null, corners: [], samples: [], names: [], absent: [], names_ok: false };

export const kilobytes = (bytes) => (bytes >= 1e6 ? `${(bytes / 1e6).toFixed(1)} MB` : `${Math.round(bytes / 1e3)} kB`);
