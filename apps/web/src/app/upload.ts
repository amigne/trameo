/**
 * Upload of a file with its progress (attached files, imports). XMLHttpRequest gives the progress, but on
 * Android its body never reaches the application (#92): there the upload goes through
 * `fetch`, which the application carries, and the progress jumps to the end.
 */
import { native } from "./native.ts";

export interface Uploaded {
  status: number;
  text: string;
}

/** Rejects only when the upload could not be made; any answer of the server resolves. */
export function uploadFile(
  method: "POST" | "PUT",
  url: string,
  contentType: string,
  file: Blob,
  onProgress: (ratio: number) => void,
): Promise<Uploaded> {
  if (native?.platform === "android") {
    return fetch(url, {
      method,
      headers: { "Content-Type": contentType },
      body: file,
    }).then(async (response) => {
      onProgress(1);
      return { status: response.status, text: await response.text() };
    });
  }
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, url);
    xhr.setRequestHeader("Content-Type", contentType);
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
    };
    xhr.onerror = () => reject(new Error("upload failed"));
    xhr.onload = () => resolve({ status: xhr.status, text: xhr.responseText });
    xhr.send(file);
  });
}
