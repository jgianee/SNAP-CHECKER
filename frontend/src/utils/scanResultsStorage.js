const DB_NAME = 'snapCheckDB';
const DB_VERSION = 1;
const STORE_NAME = 'scanResults';

let dbPromise = null;

function supportsIndexedDB() {
  return typeof window !== 'undefined' && typeof window.indexedDB !== 'undefined';
}

function openDatabase() {
  if (!supportsIndexedDB()) {
    return Promise.reject(new Error('IndexedDB is not available in this browser.'));
  }
  if (dbPromise) return dbPromise;

  dbPromise = new Promise((resolve, reject) => {
    const request = window.indexedDB.open(DB_NAME, DB_VERSION);

    request.onupgradeneeded = (event) => {
      const db = event.target.result;
      if (!db.objectStoreNames.contains(STORE_NAME)) {
        db.createObjectStore(STORE_NAME, { keyPath: 'sheetId' });
      }
    };

    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('Failed to open IndexedDB.'));
  });

  return dbPromise;
}

function idbRequestToPromise(request) {
  return new Promise((resolve, reject) => {
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => reject(request.error || new Error('IndexedDB request failed.'));
  });
}

function localStorageKey(sheetId) {
  return `scanResults_${sheetId}`;
}

function readLocalStorageResults(sheetId) {
  return JSON.parse(localStorage.getItem(localStorageKey(sheetId)) || '[]');
}

async function getStoredRecord(sheetId) {
  const db = await openDatabase();
  const tx = db.transaction(STORE_NAME, 'readonly');
  const store = tx.objectStore(STORE_NAME);
  return idbRequestToPromise(store.get(sheetId));
}

async function putStoredResults(sheetId, results) {
  const db = await openDatabase();
  const tx = db.transaction(STORE_NAME, 'readwrite');
  const store = tx.objectStore(STORE_NAME);
  await idbRequestToPromise(store.put({ sheetId, results }));
}

async function deleteStoredResults(sheetId) {
  const db = await openDatabase();
  const tx = db.transaction(STORE_NAME, 'readwrite');
  const store = tx.objectStore(STORE_NAME);
  await idbRequestToPromise(store.delete(sheetId));
}

async function migrateLocalStorageIfNeeded(sheetId, currentResults) {
  if (Array.isArray(currentResults) && currentResults.length > 0) {
    return currentResults;
  }

  const localResults = readLocalStorageResults(sheetId);
  if (!Array.isArray(localResults) || localResults.length === 0) {
    return [];
  }

  await putStoredResults(sheetId, localResults);
  localStorage.removeItem(localStorageKey(sheetId));
  return localResults;
}

export async function getScanResults(sheetId) {
  if (!sheetId) return [];
  try {
    const record = await getStoredRecord(sheetId);
    const current = Array.isArray(record?.results) ? record.results : [];
    return await migrateLocalStorageIfNeeded(sheetId, current);
  } catch (error) {
    return readLocalStorageResults(sheetId);
  }
}

export async function setScanResults(sheetId, results) {
  if (!sheetId) return;
  const safeResults = Array.isArray(results) ? results : [];
  try {
    await putStoredResults(sheetId, safeResults);
    localStorage.removeItem(localStorageKey(sheetId));
  } catch (error) {
    localStorage.setItem(localStorageKey(sheetId), JSON.stringify(safeResults));
  }
}

export async function appendScanResult(sheetId, result) {
  if (!sheetId) return;
  const previous = await getScanResults(sheetId);
  await setScanResults(sheetId, [...previous, result]);
}

export async function removeScanResults(sheetId) {
  if (!sheetId) return;
  try {
    await deleteStoredResults(sheetId);
  } catch (error) {
    // If IndexedDB is not available, fallback removal from localStorage is enough.
  }
  localStorage.removeItem(localStorageKey(sheetId));
}