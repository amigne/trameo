/**
 * Upload of a file with its progress (attached files, imports). XMLHttpRequest gives the progress, but on
 * Android its body never reaches the application (#92): there the upload goes through
 * `fetch`, which the application carries, and the progress jumps to the end. In the other
 * native applications, the WebView gives the application's protocol no `File` body
 * (#321): the bytes are read first and sent as such.
 *
 * `X-Trameo-Upload-Size` tells the server how many bytes were sent, so that a body lost on
 * the way is reported as such rather than as an empty file.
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
      headers: { "Content-Type": contentType, [SIZE_HEADER]: String(file.size) },
      body: file,
    }).then(async (response) => {
      onProgress(1);
      return { status: response.status, text: await response.text() };
    });
  }
  const body: Promise<Blob | ArrayBuffer> = native ? file.arrayBuffer() : Promise.resolve(file);
  return body.then((content) => send(method, url, contentType, content, file.size, onProgress));
}

export const SIZE_HEADER = "X-Trameo-Upload-Size";

function send(
  method: "POST" | "PUT",
  url: string,
  contentType: string,
  content: Blob | ArrayBuffer,
  size: number,
  onProgress: (ratio: number) => void,
): Promise<Uploaded> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open(method, url);
    xhr.setRequestHeader("Content-Type", contentType);
    xhr.setRequestHeader(SIZE_HEADER, String(size));
    xhr.upload.onprogress = (event) => {
      if (event.lengthComputable && event.total > 0) onProgress(event.loaded / event.total);
    };
    xhr.onerror = () => reject(new Error("upload failed"));
    xhr.onload = () => resolve({ status: xhr.status, text: xhr.responseText });
    xhr.send(content);
  });
}
