import { CONFIG } from '../config';
import { DocumentStatusResponse } from '../types/api';

const KEYS = {
  AUTH: 'vx_auth_session',
  DOCS: 'vx_recent_docs',
  USE_MOCK: 'vx_use_mock',
  API_BASE_URL: 'vx_api_base_url',
} as const;

export interface AuthSession {
  token: string;
  userId: string;
  expiresAt: number; // epoch ms
}

export function getAuthSession(): AuthSession | null {
  try {
    const raw = wx.getStorageSync(KEYS.AUTH) as AuthSession | '';
    if (!raw || typeof raw !== 'object' || !raw.token || !raw.userId) {
      return null;
    }
    if (raw.expiresAt && Date.now() >= raw.expiresAt - 60_000) {
      return null;
    }
    return raw;
  } catch {
    return null;
  }
}

export function saveAuthSession(
  token: string,
  userId: string,
  expiresInSeconds: number
): AuthSession {
  const session: AuthSession = {
    token,
    userId,
    expiresAt: Date.now() + expiresInSeconds * 1000,
  };
  try {
    wx.setStorageSync(KEYS.AUTH, session);
  } catch {
    // ignore storage quota failure
  }
  return session;
}

export function clearAuthSession(): void {
  try {
    wx.removeStorageSync(KEYS.AUTH);
  } catch {
    // ignore
  }
}

export function getUseMock(): boolean {
  try {
    const val = wx.getStorageSync(KEYS.USE_MOCK);
    if (typeof val === 'boolean') {
      return val;
    }
  } catch {
    // ignore
  }
  return CONFIG.defaultUseMock;
}

export function setUseMock(useMock: boolean): void {
  try {
    wx.setStorageSync(KEYS.USE_MOCK, useMock);
  } catch {
    // ignore
  }
}

export function getApiBaseUrl(): string {
  try {
    const custom = wx.getStorageSync(KEYS.API_BASE_URL);
    if (typeof custom === 'string' && custom.trim()) {
      return custom.trim().replace(/\/+$/, '');
    }
  } catch {
    // ignore
  }
  return CONFIG.apiBaseUrl.replace(/\/+$/, '');
}

export function getCachedDocuments(): DocumentStatusResponse[] {
  try {
    const list = wx.getStorageSync(KEYS.DOCS);
    if (Array.isArray(list)) {
      return list as DocumentStatusResponse[];
    }
  } catch {
    // ignore
  }
  return [];
}

export function upsertCachedDocument(
  doc: DocumentStatusResponse
): DocumentStatusResponse[] {
  const list = getCachedDocuments();
  const idx = list.findIndex((item) => item.doc_id === doc.doc_id);
  let next: DocumentStatusResponse[];
  if (idx >= 0) {
    next = [...list];
    next[idx] = doc;
  } else {
    next = [doc, ...list].slice(0, 30);
  }
  try {
    wx.setStorageSync(KEYS.DOCS, next);
  } catch {
    // ignore
  }
  return next;
}

export function removeCachedDocument(docId: string): DocumentStatusResponse[] {
  const next = getCachedDocuments().filter((item) => item.doc_id !== docId);
  try {
    wx.setStorageSync(KEYS.DOCS, next);
  } catch {
    // ignore
  }
  return next;
}
