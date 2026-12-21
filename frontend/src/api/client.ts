import {
  normalizeProjectEdl,
  type AuthMeResponse,
  type AuthUser,
  type ClickMarker,
  type CommandResponse,
  type ElevenLabsVoice,
  type ExportJobStatus,
  type ExportPreset,
  type ProjectEDL,
  type ProjectSummary,
  type RepoDemoJob,
  type RepoDemoMode,
  type WalkthroughFormat,
  type VoiceoverMode,
  type VoicesResponse,
} from "../types/edl";
import { ApiError, NETWORK_ERROR } from "../lib/errors";

export type {
  AuthMeResponse,
  AuthUser,
  ProjectSummary,
  RepoDemoJob,
  VoiceoverMode,
  VoicesResponse,
  ElevenLabsVoice,
};

export interface HealthStatus {
  status: string;
  ffmpeg: string | null;
  ffprobe?: string | null;
  ffmpegError?: string | null;
  fireworksConfigured?: boolean;
  elevenlabsConfigured?: boolean;
  nexusModel?: string;
  authRequired?: boolean;
}

export interface AnalyzeOptions {
  modelSize?: string;
  silenceThreshold?: number;
  useFireworks?: boolean;
  skipTranscription?: boolean;
  clickMarkers?: ClickMarker[];
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  let response: Response;
  try {
    response = await fetch(url, {
      credentials: "include",
      ...init,
    });
  } catch {
    throw NETWORK_ERROR;
  }
  if (!response.ok) {
    let detail = "";
    let hint = "";
    let code = "error";
    try {
      const body = (await response.json()) as {
        detail?: unknown;
        hint?: unknown;
        code?: unknown;
      };
      if (typeof body.detail === "string") detail = body.detail;
      if (typeof body.hint === "string") hint = body.hint;
      if (typeof body.code === "string") code = body.code;
    } catch {
      // Non-JSON error body (proxy or gateway page).
    }
    if (!detail) {
      if (response.status >= 500 || response.status === 0) {
        detail = "DemoCut is having trouble right now.";
        hint = "Wait a moment and try again. If it keeps happening, refresh the page.";
      } else if (response.status === 401) {
        detail = "Please sign in to continue.";
        hint = "Sign in or create a free account, then try again.";
      } else {
        detail = "That didn't work.";
        hint = "Check the details and try again.";
      }
    }
    throw new ApiError(detail, hint, code, response.status);
  }
  return (await response.json()) as T;
}

export function getAuthMe(): Promise<AuthMeResponse> {
  return request<AuthMeResponse>("/api/auth/me");
}

export function registerUser(opts: {
  email: string;
  password: string;
  name?: string;
}): Promise<{ user: AuthUser }> {
  return request<{ user: AuthUser }>("/api/auth/register", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(opts),
  });
}

export function loginUser(opts: {
  email: string;
  password: string;
}): Promise<{ user: AuthUser }> {
  return request<{ user: AuthUser }>("/api/auth/login", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(opts),
  });
}

export function logoutUser(): Promise<{ ok: boolean }> {
  return request<{ ok: boolean }>("/api/auth/logout", {
    method: "POST",
  });
}

export function updateUserPreferences(opts: {
  defaultVoiceId: string | null;
}): Promise<{ user: AuthUser }> {
  return request<{ user: AuthUser }>("/api/auth/preferences", {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(opts),
  });
}

export function checkHealth(): Promise<HealthStatus> {
  return request<HealthStatus>("/api/health");
}

export function listProjects(): Promise<ProjectSummary[]> {
  return request<ProjectSummary[]>("/api/projects");
}

export function openProject(projectId: string): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/edl`,
  ).then(normalizeProjectEdl);
}

export function deleteProject(
  projectId: string,
): Promise<{ deleted: string }> {
  return request<{ deleted: string }>(
    `/api/projects/${encodeURIComponent(projectId)}`,
    { method: "DELETE" },
  );
}

export function uploadRecording(file: File): Promise<ProjectEDL> {
  const form = new FormData();
  form.append("file", file);
  return request<ProjectEDL>("/api/projects/upload", {
    method: "POST",
    body: form,
  }).then(normalizeProjectEdl);
}

export function loadSampleProject(): Promise<ProjectEDL> {
  return request<ProjectEDL>("/api/projects/sample?kind=film", {
    method: "POST",
  }).then(normalizeProjectEdl);
}

export interface RepoDemoOptions {
  repoUrl: string;
  mode?: RepoDemoMode;
  liveUrl?: string;
  useFireworks?: boolean;
  backdrop?: string;
  useElevenLabs?: boolean;
  elevenlabsVoiceId?: string;
  /** Walkthrough length to aim for, in seconds (20 to 180). */
  targetDurationSec?: number;
  /** Walkthroughs only: film or tour. */
  format?: WalkthroughFormat;
  /** Walkthroughs only: whether the voice-over is heard. */
  narration?: boolean;
}

export function repoDemoBody(opts: RepoDemoOptions): string {
  return JSON.stringify({
    repoUrl: opts.repoUrl,
    mode: opts.mode ?? "walkthrough",
    ...(opts.liveUrl ? { liveUrl: opts.liveUrl } : {}),
    ...(opts.useFireworks !== undefined
      ? { useFireworks: opts.useFireworks }
      : {}),
    ...(opts.backdrop ? { backdrop: opts.backdrop } : {}),
    ...(opts.useElevenLabs !== undefined
      ? { useElevenLabs: opts.useElevenLabs }
      : {}),
    ...(opts.elevenlabsVoiceId
      ? { elevenlabsVoiceId: opts.elevenlabsVoiceId }
      : {}),
    ...(opts.targetDurationSec !== undefined
      ? { targetDurationSec: opts.targetDurationSec }
      : {}),
    ...(opts.format ? { format: opts.format } : {}),
    ...(opts.narration !== undefined ? { narration: opts.narration } : {}),
  });
}

/** Builds the demo in one request and resolves once the project is ready. */
export function generateRepoDemo(
  repoUrl: string,
  mode: RepoDemoMode = "walkthrough",
  useFireworks?: boolean,
  backdrop?: string,
  useElevenLabs?: boolean,
  elevenlabsVoiceId?: string,
  liveUrl?: string,
  targetDurationSec?: number,
): Promise<ProjectEDL> {
  return request<ProjectEDL>("/api/projects/from-repo", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: repoDemoBody({
      repoUrl,
      mode,
      liveUrl,
      useFireworks,
      backdrop,
      useElevenLabs,
      elevenlabsVoiceId,
      targetDurationSec,
    }),
  }).then(normalizeProjectEdl);
}

/** Starts the demo build in the background. Follow it with `getRepoDemoJob`. */
export function startRepoDemo(opts: RepoDemoOptions): Promise<RepoDemoJob> {
  return request<RepoDemoJob>("/api/projects/from-repo/start", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: repoDemoBody(opts),
  });
}

export function getRepoDemoJob(jobId: string): Promise<RepoDemoJob> {
  return request<RepoDemoJob>(
    `/api/projects/from-repo/jobs/${encodeURIComponent(jobId)}`,
  );
}

export function runDirectorCommand(
  projectId: string,
  instruction: string,
  useFireworks?: boolean,
): Promise<CommandResponse> {
  return request<CommandResponse>(
    `/api/projects/${encodeURIComponent(projectId)}/command`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        instruction,
        ...(useFireworks !== undefined ? { useFireworks } : {}),
      }),
    },
  ).then((response) => ({
    ...response,
    unapplied: response.unapplied ?? [],
    edl: normalizeProjectEdl(response.edl),
  }));
}

export function analyzeProject(
  projectId: string,
  opts: AnalyzeOptions = {},
): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/analyze`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(opts),
    },
  ).then(normalizeProjectEdl);
}

export function saveEdl(projectId: string, edl: ProjectEDL): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/edl`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(edl),
    },
  ).then(normalizeProjectEdl);
}

export function reanalyzeSilences(
  projectId: string,
  silenceThreshold: number,
): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/reanalyze-silences`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ silenceThreshold }),
    },
  ).then(normalizeProjectEdl);
}

export function startExport(
  projectId: string,
  preset: ExportPreset = "studio-1080p",
): Promise<ExportJobStatus> {
  return request<ExportJobStatus>(
    `/api/projects/${encodeURIComponent(projectId)}/export`,
    {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ preset }),
    },
  );
}

export function getExportStatus(jobId: string): Promise<ExportJobStatus> {
  return request<ExportJobStatus>(
    `/api/exports/${encodeURIComponent(jobId)}`,
  );
}

/**
 * List ElevenLabs voices. An optional session API key is sent via the
 * `X-ElevenLabs-Api-Key` header — it stays in React state / memory only and
 * is never written to localStorage or disk.
 */
export function listElevenLabsVoices(apiKey?: string): Promise<VoicesResponse> {
  return request<VoicesResponse>("/api/voiceover/voices", {
    ...(apiKey ? { headers: { "X-ElevenLabs-Api-Key": apiKey } } : {}),
  });
}

/**
 * Create an ElevenLabs Instant Voice Clone from a recorded or uploaded sample.
 * The optional session API key travels in `X-ElevenLabs-Api-Key` only.
 */
export function cloneElevenLabsVoice(
  audioFile: File,
  opts: {
    name: string;
    description?: string;
    removeBackgroundNoise?: boolean;
  },
  apiKey?: string,
): Promise<{ voice: ElevenLabsVoice }> {
  const form = new FormData();
  form.append("file", audioFile);
  form.append("name", opts.name);
  if (opts.description) {
    form.append("description", opts.description);
  }
  form.append(
    "removeBackgroundNoise",
    String(opts.removeBackgroundNoise ?? true),
  );
  return request<{ voice: ElevenLabsVoice }>("/api/voiceover/voices/clone", {
    method: "POST",
    ...(apiKey ? { headers: { "X-ElevenLabs-Api-Key": apiKey } } : {}),
    body: form,
  });
}

export function deleteElevenLabsVoice(
  voiceId: string,
  apiKey?: string,
): Promise<{ deleted: string }> {
  return request<{ deleted: string }>(
    `/api/voiceover/voices/${encodeURIComponent(voiceId)}`,
    {
      method: "DELETE",
      ...(apiKey ? { headers: { "X-ElevenLabs-Api-Key": apiKey } } : {}),
    },
  );
}

export function uploadRecordedVoiceover(
  projectId: string,
  audioFile: File,
  opts: {
    mode: VoiceoverMode;
    startTime?: number;
    endTime?: number;
    useFireworks?: boolean;
  },
): Promise<ProjectEDL> {
  const form = new FormData();
  form.append("file", audioFile);
  form.append("mode", opts.mode);
  if (opts.startTime !== undefined) {
    form.append("startTime", String(opts.startTime));
  }
  if (opts.endTime !== undefined) {
    form.append("endTime", String(opts.endTime));
  }
  form.append("useFireworks", String(opts.useFireworks ?? false));
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/voiceover/record`,
    { method: "POST", body: form },
  ).then(normalizeProjectEdl);
}

/**
 * Generate an ElevenLabs voiceover for a script and place it on the project.
 * The optional API key travels in the `X-ElevenLabs-Api-Key` header only —
 * never persisted to localStorage or disk.
 */
export function generateElevenLabsVoiceover(
  projectId: string,
  opts: {
    script: string;
    voiceId?: string;
    mode: VoiceoverMode;
    startTime?: number;
    endTime?: number;
    useFireworks?: boolean;
  },
  apiKey?: string,
): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/voiceover/elevenlabs`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(apiKey ? { "X-ElevenLabs-Api-Key": apiKey } : {}),
      },
      body: JSON.stringify({
        script: opts.script,
        ...(opts.voiceId ? { voiceId: opts.voiceId } : {}),
        mode: opts.mode,
        ...(opts.startTime !== undefined ? { startTime: opts.startTime } : {}),
        ...(opts.endTime !== undefined ? { endTime: opts.endTime } : {}),
        ...(opts.useFireworks !== undefined
          ? { useFireworks: opts.useFireworks }
          : {}),
      }),
    },
  ).then(normalizeProjectEdl);
}

export function uploadBackdropImage(
  projectId: string,
  image: File,
): Promise<ProjectEDL> {
  const form = new FormData();
  form.append("file", image);
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/backdrop-image`,
    { method: "POST", body: form },
  ).then(normalizeProjectEdl);
}

export function uploadMusic(projectId: string, track: File): Promise<ProjectEDL> {
  const form = new FormData();
  form.append("file", track);
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/music`,
    { method: "POST", body: form },
  ).then(normalizeProjectEdl);
}

export function removeMusic(projectId: string): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/music`,
    { method: "DELETE" },
  ).then(normalizeProjectEdl);
}

export function removeBackdropImage(projectId: string): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/backdrop-image`,
    { method: "DELETE" },
  ).then(normalizeProjectEdl);
}
