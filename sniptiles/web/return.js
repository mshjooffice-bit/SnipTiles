// Persist a browser-managed WebRTC certificate, never the QR, PIN or a bearer
// credential. The desktop alone decides whether the two-minute window is open.
async function entry(label, value) {
  if (!label || !window.indexedDB) return null;
  return new Promise(resolve => {
    const request = indexedDB.open('sniptiles-return',1);
    request.onupgradeneeded = () => request.result.createObjectStore('identity');
    request.onblocked = request.onerror = () => resolve(null);
    request.onsuccess = () => {
      const db = request.result;
      try {
        const tx = db.transaction('identity',value===undefined ? 'readonly':'readwrite');
        const store = tx.objectStore('identity');
        const op = value===undefined ? store.get(label) :
          value===null ? store.delete(label) : store.put(value,label);
        tx.oncomplete = () => resolve(op.result);
        tx.onabort = tx.onerror = () => resolve(null);
      } catch { resolve(null); }
      finally { db.close(); }
    };
  });
}
function bounded(request) {
  return Promise.race([request.catch(()=>null),new Promise(resolve=>setTimeout(()=>resolve(null),1800))]);
}
export async function createIdentity() {
  if (!window.RTCPeerConnection?.generateCertificate) return null;
  try {
    return await bounded(RTCPeerConnection.generateCertificate({name:'ECDSA',namedCurve:'P-256'}));
  } catch { return null; }
}
export function recall(label) {
  try {
    if (localStorage.getItem('sniptiles-left')===label) return null;
  } catch { /* Storage may be disabled. The certificate check still applies. */ }
  return bounded(entry(label));
}
export const remember = (label,cert) => bounded(entry(label,cert));
export function forget(label) {
  // A non-secret tombstone takes effect before a tab can close mid-deletion.
  try { localStorage.setItem('sniptiles-left',label); } catch { /* Best effort. */ }
  return bounded(entry(label,null));
}
