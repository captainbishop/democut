import type {
  ClickMarker,
  ExportJobStatus,
  ExportPreset,
  ProjectEDL,
} from "../types/edl";

export interface HealthStatus {
  status: string;
  ffmpeg: string | null;
  ffprobe?: string | null;
  ffmpegError?: string | null;
}

export interface AnalyzeOptions {
  modelSize?: string;
  silenceThreshold?: number;
  useFireworks?: boolean;
  skipTranscription?: boolean;
  clickMarkers?: ClickMarker[];
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const response = await fetch(url, init);
  if (!response.ok) {
    let detail = "";
    try {
      const body = (await response.json()) as { detail?: unknown };
      if (typeof body.detail === "string") {
        detail = body.detail;
      } else if (body.detail !== undefined) {
        detail = JSON.stringify(body.detail);
      }
    } catch {
      // Non-JSON error body; fall through to status text.
    }
    throw new Error(detail || `Request failed (${response.status})`);
  }
  return (await response.json()) as T;
}

export function checkHealth(): Promise<HealthStatus> {
  return request<HealthStatus>("/api/health");
}

export function uploadRecording(file: File): Promise<ProjectEDL> {
  const form = new FormData();
  form.append("file", file);
  return request<ProjectEDL>("/api/projects/upload", {
    method: "POST",
    body: form,
  });
}

export function loadSampleProject(): Promise<ProjectEDL> {
  return request<ProjectEDL>("/api/projects/sample", { method: "POST" });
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
  );
}

export function saveEdl(projectId: string, edl: ProjectEDL): Promise<ProjectEDL> {
  return request<ProjectEDL>(
    `/api/projects/${encodeURIComponent(projectId)}/edl`,
    {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(edl),
    },
  );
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
