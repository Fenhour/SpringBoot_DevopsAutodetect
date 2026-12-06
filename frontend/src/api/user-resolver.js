/**
 * User name resolver — caches userId → displayName mappings.
 * Batch-resolves unknown IDs via admin user search API.
 */
import { apiRequest } from './client.js';

/** @type {Map<number, string>} */
const nameCache = new Map();

/** @type {Set<number>} */
const pendingIds = new Set();

let batchTimer = null;
let batchResolve = null;

/**
 * Get display name for a user ID. Returns cached name or "用户{id}" as fallback.
 * Triggers a background batch resolve for unknown IDs.
 * @param {number} userId
 * @returns {string}
 */
export function getUserDisplayName(userId) {
  const id = Number(userId);
  if (!id || id <= 0) return '—';
  if (nameCache.has(id)) return nameCache.get(id);

  // Queue for batch resolution
  pendingIds.add(id);
  scheduleBatch();

  return `用户${id}`;
}

/**
 * Get display name asynchronously — returns a promise.
 * @param {number} userId
 * @returns {Promise<string>}
 */
export async function resolveUserDisplayName(userId) {
  const id = Number(userId);
  if (!id || id <= 0) return '—';
  if (nameCache.has(id)) return nameCache.get(id);

  try {
    const res = await apiRequest('GET', '/api/v1/admin/users', {
      query: { userId: id, page: 1, size: 1 },
    });
    const list = res.data?.code === 0 ? res.data.data?.list : null;
    if (list && list.length > 0 && Number(list[0].userId) === id) {
      const name = list[0].displayName || `用户${id}`;
      nameCache.set(id, name);
      return name;
    }
  } catch {
    // fall through
  }
  nameCache.set(id, `用户${id}`);
  return `用户${id}`;
}

/**
 * Resolve multiple user IDs at once. Returns a Map of userId → displayName.
 * @param {number[]} ids
 * @returns {Promise<Map<number, string>>}
 */
export async function resolveUserDisplayNames(ids) {
  const uniqueIds = [...new Set(ids.map(Number).filter((id) => id > 0 && !nameCache.has(id)))];
  if (uniqueIds.length === 0) {
    const result = new Map();
    ids.forEach((id) => result.set(id, nameCache.get(id) || `用户${id}`));
    return result;
  }

  // Batch up to 50 IDs per request
  const batchSize = 50;
  for (let i = 0; i < uniqueIds.length; i += batchSize) {
    const batch = uniqueIds.slice(i, i + batchSize);
    try {
      // Try to search by user IDs
      const res = await apiRequest('GET', '/api/v1/admin/users', {
        query: { page: 1, size: batch.length + 10 },
      });
      const list = res.data?.code === 0 ? res.data.data?.list : [];
      for (const user of list) {
        const uid = Number(user.userId);
        if (uid > 0) {
          nameCache.set(uid, user.displayName || `用户${uid}`);
        }
      }
    } catch {
      // ignore — individual lookups will fall back
    }
  }

  // Fill in any remaining unknowns
  for (const id of uniqueIds) {
    if (!nameCache.has(id)) {
      nameCache.set(id, `用户${id}`);
    }
  }

  const result = new Map();
  ids.forEach((id) => result.set(id, nameCache.get(id) || `用户${id}`));
  return result;
}

function scheduleBatch() {
  if (batchTimer) return;
  batchTimer = setTimeout(async () => {
    batchTimer = null;
    const ids = [...pendingIds];
    pendingIds.clear();
    if (ids.length > 0) {
      await resolveUserDisplayNames(ids);
      // Notify listeners that names are ready
      if (typeof batchResolve === 'function') {
        batchResolve();
        batchResolve = null;
      }
    }
  }, 100);
}

/**
 * Register a callback for when pending batch resolves complete.
 * @param {() => void} fn
 */
export function onNamesResolved(fn) {
  batchResolve = fn;
}

/**
 * Clear the name cache (e.g., on logout).
 */
export function clearUserCache() {
  nameCache.clear();
  pendingIds.clear();
}
