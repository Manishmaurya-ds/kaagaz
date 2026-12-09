// Small wrapper around the Kaagaz HTTP API.

async function json(res) {
  let body = {};
  try { body = await res.json(); } catch (e) { /* not JSON */ }
  if (!res.ok) {
    const err = new Error(body.error || `Server error (${res.status})`);
    err.status = res.status;
    err.limit = body.limit || null;
    throw err;
  }
  return body;
}

export const getTools = () => fetch('/api/tools').then(json);
export const fileInfo = (id) => fetch(`/api/file/${id}/info`).then(json);
export const formFields = (id) => fetch(`/api/file/${id}/fields`).then(json);
export const pageUrl = (id, n, w = 300) => `/api/file/${id}/page/${n}?w=${Math.round(w)}`;
export const downloadUrl = (id, inline = false) => `/api/file/${id}/download${inline ? '?inline=1' : ''}`;

export function run(tool, files, options) {
  return fetch(`/api/run/${tool}`, {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ files, options }),
  }).then(json);
}

/** Upload one File. onProgress(0..1). Resolves with the stored file's metadata. */
export function upload(file, onProgress) {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    const fd = new FormData();
    fd.append('file', file, file.name);
    xhr.open('POST', '/api/upload');
    xhr.upload.onprogress = (e) => e.lengthComputable && onProgress && onProgress(e.loaded / e.total);
    xhr.onload = () => {
      let body = {};
      try { body = JSON.parse(xhr.responseText); } catch (e) { /* ignore */ }
      if (xhr.status >= 200 && xhr.status < 300) resolve(body);
      else {
        const err = new Error(body.error || `Upload failed (${xhr.status})`);
        err.status = xhr.status;
        err.limit = body.limit || null;
        reject(err);
      }
    };
    xhr.onerror = () => reject(new Error('Upload failed. Check your connection.'));
    xhr.send(fd);
  });
}

/** Upload a Blob made in the browser (canvas, generated file) under a name. */
export function uploadBlob(blob, name, onProgress) {
  return upload(new File([blob], name, { type: blob.type }), onProgress);
}
