import { z } from "zod";
import {
  AnalysisJobStatusSchema,
  BrewDetailSchema,
  BrewListItemSchema,
  BrewNoteSchema,
  DetectedEquipmentItemSchema,
  ExportResponseSchema,
  MyGearProfileSchema,
  ObjectPromptItemSchema,
  ProcessStepSchema,
  SensoryLogSchema,
} from "../schemas/brewSchemas.js";

const ENV_API_BASE = (import.meta.env?.VITE_API_BASE_URL || "").replace(/\/+$/, "");

export function getApiBaseUrl() {
  try {
    const override = window.localStorage.getItem("brewtipo.apiBaseUrl");
    if (override && override.trim()) {
      return override.trim().replace(/\/+$/, "");
    }
  } catch {
    // Ignore storage errors
  }
  return ENV_API_BASE;
}

export function setApiBaseUrl(url) {
  try {
    const cleaned = (url || "").trim().replace(/\/+$/, "");
    if (cleaned) {
      window.localStorage.setItem("brewtipo.apiBaseUrl", cleaned);
    } else {
      window.localStorage.removeItem("brewtipo.apiBaseUrl");
    }
  } catch {
    // Ignore storage errors
  }
}

export function getBearerToken() {
  try {
    return (
      window.localStorage.getItem("brewtipo.authToken") ||
      window.localStorage.getItem("brewtipo.bearerToken") ||
      ""
    );
  } catch {
    return "";
  }
}

export function setBearerToken(token) {
  try {
    const cleaned = (token || "").trim();
    if (cleaned) {
      window.localStorage.setItem("brewtipo.bearerToken", cleaned);
    } else {
      window.localStorage.removeItem("brewtipo.bearerToken");
    }
  } catch {
    // Ignore storage errors
  }
}

export function setAuthToken(token) {
  try {
    const cleaned = (token || "").trim();
    if (cleaned) {
      window.localStorage.setItem("brewtipo.authToken", cleaned);
    } else {
      window.localStorage.removeItem("brewtipo.authToken");
    }
  } catch {
    // Ignore storage errors
  }
}

export function getMediaToken() {
  try {
    return window.localStorage.getItem("brewtipo.mediaToken") || "";
  } catch {
    return "";
  }
}

export function setMediaToken(token) {
  try {
    const cleaned = (token || "").trim();
    if (cleaned) {
      window.localStorage.setItem("brewtipo.mediaToken", cleaned);
    } else {
      window.localStorage.removeItem("brewtipo.mediaToken");
    }
  } catch {
    // Ignore storage errors
  }
}

export function clearAuthTokens() {
  setAuthToken("");
  setMediaToken("");
  setBearerToken("");
}

export function resolveApiUrl(path) {
  if (!path) return "";
  if (/^https?:\/\//i.test(path)) return path;
  const base = getApiBaseUrl();
  return `${base}${path.startsWith("/") ? path : `/${path}`}`;
}

export function resolveMediaUrl(path) {
  const url = resolveApiUrl(path);
  if (!url) return "";
  const mediaToken = getMediaToken();
  if (!mediaToken) return url;
  const sep = url.includes("?") ? "&" : "?";
  return `${url}${sep}mt=${encodeURIComponent(mediaToken)}`;
}

export function frameImageUrl(brewId, timeS) {
  return resolveMediaUrl(`/api/brews/${brewId}/frames/${timeS}`);
}

export function pourMapPdfUrl(brewId, { inline = false } = {}) {
  const path = `/api/brews/${brewId}/pour-map.pdf${inline ? "?inline=1" : ""}`;
  return resolveMediaUrl(path);
}

export async function downloadPourMapPdf(brewId, brewLabel = "brew") {
  const headers = new Headers();
  const bearer = getBearerToken();
  if (bearer) {
    headers.set("Authorization", `Bearer ${bearer}`);
  }
  const base = getApiBaseUrl();
  const url = pourMapPdfUrl(brewId, { inline: false });
  const resp = await fetch(url, {
    method: "GET",
    credentials: base ? "include" : "same-origin",
    headers,
  });
  if (!resp.ok) {
    let detail = `Could not generate Pour Map PDF (HTTP ${resp.status}).`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        detail = typeof errBody.detail === "string" ? errBody.detail : detail;
      }
    } catch {
      // Ignore non-JSON error body
    }
    throw new Error(detail);
  }
  const blob = await resp.blob();
  const slug =
    String(brewLabel || "brew")
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "_")
      .replace(/^_+|_+$/g, "")
      .slice(0, 48) || "brew";
  const filename = `brewtipo_pour_map_${slug}.pdf`;
  const blobUrl = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = blobUrl;
  link.download = filename;
  document.body.appendChild(link);
  link.click();
  document.body.removeChild(link);
  setTimeout(() => URL.revokeObjectURL(blobUrl), 10_000);
  return filename;
}

const SessionSchema = z.object({
  authenticated: z.boolean(),
  username: z.string().nullable(),
  email: z.string().nullable().optional().default(null),
  email_verified: z.boolean().optional().default(false),
  verification_required: z.boolean().optional().default(false),
  detail: z.string().nullable().optional().default(null),
  csrf_token: z.string(),
  auth_token: z.string().nullable().optional().default(null),
  media_token: z.string().nullable().optional().default(null),
});

const MessageSchema = z.object({
  detail: z.string(),
  csrf_token: z.string(),
});

let cachedCsrfToken = "";

function buildNonJsonError(base, status) {
  const hint = base
    ? `The server at ${base} returned an unexpected page instead of BrewTIPO API JSON (HTTP ${status}). Check your backend server URL.`
    : "No BrewTIPO backend server is connected to this site yet. Set VITE_API_BASE_URL in Netlify or use 'Connect to a custom server' below.";
  const err = new Error(hint);
  err.status = status;
  err.isBackendMisconfigured = true;
  return err;
}

async function apiFetch(path, options = {}, responseSchema = null) {
  const method = (options.method || "GET").toUpperCase();
  const headers = new Headers(options.headers || {});
  const bearer = getBearerToken();

  if (bearer && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${bearer}`);
  }
  if (!(options.body instanceof FormData) && !headers.has("Content-Type") && options.body) {
    headers.set("Content-Type", "application/json");
  }
  if (method !== "GET" && method !== "HEAD" && cachedCsrfToken) {
    headers.set("X-CSRFToken", cachedCsrfToken);
  }

  const base = getApiBaseUrl();
  const timeoutMs = options.timeoutMs ?? 75_000;
  const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
  const timer =
    controller && timeoutMs > 0
      ? setTimeout(() => controller.abort(), timeoutMs)
      : null;

  let resp;
  try {
    resp = await fetch(resolveApiUrl(path), {
      credentials: base ? "include" : "same-origin",
      ...options,
      signal: options.signal || controller?.signal,
      headers,
    });
  } catch (err) {
    if (err?.name === "AbortError") {
      const timeoutErr = new Error("Request timed out. Check your connection and try again.");
      timeoutErr.isNetworkError = true;
      throw timeoutErr;
    }
    const targetHint = base
      ? `Could not reach server at ${base}. Check the address or make sure the backend is running.`
      : "Could not reach the BrewTIPO backend on http://127.0.0.1:8000. Make sure the Django server is running.";
    const netErr = new Error(targetHint);
    netErr.cause = err;
    netErr.isNetworkError = true;
    throw netErr;
  } finally {
    if (timer) clearTimeout(timer);
  }

  if (!resp.ok) {
    if (resp.status === 401 && !path.startsWith("/api/auth/") && typeof window !== "undefined") {
      clearAuthTokens();
      window.dispatchEvent(new CustomEvent("brewtipo:unauthorized"));
    }
    let detail = `${resp.status} ${resp.statusText}`;
    try {
      const errBody = await resp.json();
      if (errBody?.detail) {
        detail = typeof errBody.detail === "string" ? errBody.detail : JSON.stringify(errBody.detail);
      }
    } catch {
      // Ignore non-JSON error bodies
    }
    const err = new Error(detail);
    err.status = resp.status;
    throw err;
  }

  if (resp.status === 204) {
    return null;
  }

  const contentType = (resp.headers?.get?.("content-type") || "").toLowerCase();
  if (!contentType.includes("application/json")) {
    throw buildNonJsonError(base, resp.status);
  }

  let data;
  try {
    data = await resp.json();
  } catch {
    throw buildNonJsonError(base, resp.status);
  }
  if (responseSchema) {
    return responseSchema.parse(data);
  }
  return data;
}

function persistSessionTokens(session) {
  cachedCsrfToken = session.csrf_token;
  if (session.authenticated) {
    if (session.auth_token) {
      setAuthToken(session.auth_token);
    }
    if (session.media_token) {
      setMediaToken(session.media_token);
    }
  } else {
    clearAuthTokens();
  }
}

async function ensureCsrfToken() {
  if (!cachedCsrfToken) {
    await fetchSession();
  }
}

export async function fetchSession() {
  const session = await apiFetch("/api/auth/session", {}, SessionSchema);
  persistSessionTokens(session);
  return session;
}

export async function login(credentials) {
  await ensureCsrfToken();
  const session = await apiFetch(
    "/api/auth/login",
    {
      method: "POST",
      body: JSON.stringify(credentials),
    },
    SessionSchema,
  );
  persistSessionTokens(session);
  if (credentials?.token) {
    setBearerToken(credentials.token);
  }
  return session;
}

export async function register(credentials) {
  await ensureCsrfToken();
  const session = await apiFetch(
    "/api/auth/register",
    {
      method: "POST",
      body: JSON.stringify(credentials),
    },
    SessionSchema,
  );
  cachedCsrfToken = session.csrf_token;
  return session;
}

export async function verifyEmail(token) {
  await ensureCsrfToken();
  const session = await apiFetch(
    "/api/auth/verify-email",
    {
      method: "POST",
      body: JSON.stringify({ token }),
    },
    SessionSchema,
  );
  persistSessionTokens(session);
  return session;
}

export async function resendVerification(email) {
  await ensureCsrfToken();
  const res = await apiFetch(
    "/api/auth/resend-verification",
    {
      method: "POST",
      body: JSON.stringify({ email }),
    },
    MessageSchema,
  );
  cachedCsrfToken = res.csrf_token;
  return res;
}

export async function changePassword({ current_password, new_password }) {
  const session = await apiFetch(
    "/api/auth/change-password",
    {
      method: "POST",
      body: JSON.stringify({ current_password, new_password }),
    },
    SessionSchema,
  );
  persistSessionTokens(session);
  return session;
}

export async function logout() {
  try {
    const session = await apiFetch("/api/auth/logout", { method: "POST" }, SessionSchema);
    cachedCsrfToken = session.csrf_token;
    return session;
  } finally {
    clearAuthTokens();
    try {
      window.localStorage.removeItem("brewtipo.tasterName");
      window.localStorage.removeItem("brewtipo.defaultConsent");
    } catch {
      // Ignore storage errors
    }
  }
}

export async function listBrews() {
  return apiFetch("/api/brews", {}, z.array(BrewListItemSchema));
}

export async function getBrew(brewId) {
  return apiFetch(`/api/brews/${brewId}`, {}, BrewDetailSchema);
}

export async function createBrew(payload) {
  return apiFetch(
    "/api/brews",
    { method: "POST", body: JSON.stringify(payload) },
    BrewDetailSchema,
  );
}

export async function deleteBrew(brewId) {
  return apiFetch(`/api/brews/${brewId}`, { method: "DELETE" });
}

export function uploadBrewMedia(brewId, kind, file, { onProgress, signal } = {}) {
  const form = new FormData();
  form.append("kind", kind);
  form.append("file", file);

  if (typeof XMLHttpRequest === "undefined" || !onProgress) {
    return apiFetch(`/api/brews/${brewId}/media`, {
      method: "POST",
      body: form,
      timeoutMs: 15 * 60 * 1000,
      signal,
    });
  }

  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", resolveApiUrl(`/api/brews/${brewId}/media`), true);
    xhr.withCredentials = true;
    xhr.timeout = 15 * 60 * 1000;
    const bearer = getBearerToken();
    if (bearer) {
      xhr.setRequestHeader("Authorization", `Bearer ${bearer}`);
    }
    if (cachedCsrfToken) {
      xhr.setRequestHeader("X-CSRFToken", cachedCsrfToken);
    }

    if (signal) {
      if (signal.aborted) {
        xhr.abort();
        reject(new Error("Upload cancelled."));
        return;
      }
      signal.addEventListener("abort", () => xhr.abort(), { once: true });
    }

    xhr.upload.onprogress = (evt) => {
      if (evt.lengthComputable && evt.total > 0) {
        onProgress(Math.min(1, evt.loaded / evt.total), evt.loaded, evt.total);
      }
    };

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          resolve(JSON.parse(xhr.responseText));
        } catch {
          resolve({});
        }
      } else {
        if (xhr.status === 401 && typeof window !== "undefined") {
          clearAuthTokens();
          window.dispatchEvent(new CustomEvent("brewtipo:unauthorized"));
        }
        let detail = `${xhr.status} ${xhr.statusText}`;
        try {
          const errBody = JSON.parse(xhr.responseText);
          if (errBody?.detail) {
            detail =
              typeof errBody.detail === "string"
                ? errBody.detail
                : JSON.stringify(errBody.detail);
          }
        } catch {
          // Ignore non-JSON error body
        }
        reject(new Error(detail));
      }
    };

    xhr.ontimeout = () => reject(new Error("Upload timed out. Please try again on a faster connection."));
    xhr.onabort = () => reject(new Error("Upload cancelled."));
    xhr.onerror = () => reject(new Error("Network error while uploading media"));
    xhr.send(form);
  });
}

export async function savePrompts(brewId, prompts) {
  return apiFetch(
    `/api/brews/${brewId}/prompts`,
    { method: "PUT", body: JSON.stringify({ prompts }) },
    z.array(ObjectPromptItemSchema),
  );
}

export async function startAnalysis(brewId, config = {}) {
  return apiFetch(
    `/api/brews/${brewId}/analyze`,
    { method: "POST", body: JSON.stringify(config) },
    AnalysisJobStatusSchema,
  );
}

export async function getJobStatus(jobId) {
  return apiFetch(`/api/jobs/${jobId}`, {}, AnalysisJobStatusSchema);
}

export async function savePhases(brewId, processSteps) {
  return apiFetch(
    `/api/brews/${brewId}/phases`,
    { method: "PUT", body: JSON.stringify({ process_steps: processSteps }) },
    z.array(ProcessStepSchema),
  );
}

export async function saveEquipment(brewId, detectedEquipment) {
  return apiFetch(
    `/api/brews/${brewId}/equipment`,
    { method: "PUT", body: JSON.stringify({ detected_equipment: detectedEquipment }) },
    z.array(DetectedEquipmentItemSchema),
  );
}

export async function saveSensory(brewId, submission) {
  return apiFetch(
    `/api/brews/${brewId}/sensory`,
    { method: "PUT", body: JSON.stringify(submission) },
    SensoryLogSchema,
  );
}

export async function exportBrew(brewId) {
  return apiFetch(`/api/brews/${brewId}/export`, { method: "POST" }, ExportResponseSchema);
}

export async function saveSuggestionFeedback(brewId, suggestionIndex, helpful) {
  return apiFetch(
    `/api/brews/${brewId}/suggestions/feedback`,
    {
      method: "PUT",
      body: JSON.stringify({ index: suggestionIndex, helpful }),
    },
    BrewNoteSchema,
  );
}

export async function getMyGear() {
  return apiFetch("/api/gear", {}, MyGearProfileSchema);
}

export async function saveMyGear(profile) {
  return apiFetch(
    "/api/gear",
    { method: "PUT", body: JSON.stringify(profile) },
    MyGearProfileSchema,
  );
}
