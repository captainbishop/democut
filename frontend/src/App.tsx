import { useEffect, useState } from "react";
import { Film, Sparkles, Upload } from "lucide-react";
import type { ProjectEDL } from "./types/edl";

interface HealthStatus {
  status: string;
  ffmpeg: string | null;
}

export default function App() {
  const [health, setHealth] = useState<HealthStatus | null>(null);
  const [project, setProject] = useState<ProjectEDL | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    fetch("/api/health")
      .then((r) => r.json())
      .then(setHealth)
      .catch(() => setHealth({ status: "offline", ffmpeg: null }));
  }, []);

  async function handleFileSelect(file: File) {
    setUploading(true);
    setError(null);
    try {
      const form = new FormData();
      form.append("file", file);
      const res = await fetch("/api/projects/upload", { method: "POST", body: form });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || `Upload failed (${res.status})`);
      }
      const edl: ProjectEDL = await res.json();
      setProject(edl);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Upload failed");
    } finally {
      setUploading(false);
    }
  }

  return (
    <div className="min-h-screen flex flex-col bg-zinc-950 text-zinc-100">
      <header className="h-14 border-b border-zinc-800/80 px-6 flex items-center justify-between">
        <div className="flex items-center gap-2.5 font-semibold tracking-tight">
          <div className="h-7 w-7 rounded-lg bg-indigo-500/20 border border-indigo-400/40 flex items-center justify-center text-indigo-300">
            <Film className="h-4 w-4" />
          </div>
          <span>DemoCut</span>
          <span className="text-xs font-normal text-zinc-400 bg-zinc-900 border border-zinc-800 rounded-full px-2 py-0.5">
            Local Studio
          </span>
        </div>
        <div className="flex items-center gap-2 text-xs text-zinc-400">
          <span
            className={`h-2 w-2 rounded-full ${
              health?.status === "ok" ? "bg-emerald-400" : "bg-amber-400"
            }`}
          />
          <span>
            {health?.status === "ok" ? "Engine ready" : "Backend offline (start uvicorn :8000)"}
          </span>
        </div>
      </header>

      <main className="flex-1 flex items-center justify-center p-6">
        {!project ? (
          <div className="w-full max-w-xl rounded-2xl border border-zinc-800 bg-zinc-900/50 p-10 text-center space-y-6">
            <div className="mx-auto h-12 w-12 rounded-xl bg-indigo-500/15 border border-indigo-400/30 flex items-center justify-center text-indigo-300">
              <Sparkles className="h-6 w-6" />
            </div>
            <div className="space-y-2">
              <h1 className="text-2xl font-semibold tracking-tight">
                Turn raw screen recordings into crisp demos
              </h1>
              <p className="text-sm text-zinc-400">
                Drop a recording to normalize to 30fps, transcribe word-by-word, strip dead air,
                and auto-zoom onto active regions.
              </p>
            </div>

            <label className="block cursor-pointer rounded-xl border border-dashed border-zinc-700 hover:border-indigo-400/70 hover:bg-zinc-900/80 transition p-8">
              <input
                type="file"
                accept=".mp4,.mov,.webm,.mkv,.m4v"
                className="hidden"
                disabled={uploading}
                onChange={(e) => {
                  const f = e.target.files?.[0];
                  if (f) handleFileSelect(f);
                }}
              />
              <Upload className="h-6 w-6 mx-auto mb-2 text-zinc-400" />
              <div className="text-sm font-medium">
                {uploading ? "Ingesting & normalizing video..." : "Click to upload MP4 / MOV / WebM"}
              </div>
              <div className="text-xs text-zinc-500 mt-1">100% local processing</div>
            </label>

            {error && (
              <div className="text-xs text-rose-300 bg-rose-950/50 border border-rose-900 rounded-lg px-3 py-2">
                {error}
              </div>
            )}
          </div>
        ) : (
          <div className="w-full max-w-4xl space-y-4">
            <div className="flex items-center justify-between">
              <div>
                <h2 className="text-lg font-semibold">{project.source.filename}</h2>
                <p className="text-xs text-zinc-400">
                  {project.source.width}×{project.source.height} · {project.source.fps} fps ·{" "}
                  {project.source.duration.toFixed(1)}s · {project.waveform.peaks.length} waveform
                  buckets
                </p>
              </div>
              <button
                onClick={() => setProject(null)}
                className="text-xs px-3 py-1.5 rounded-lg border border-zinc-800 hover:bg-zinc-900"
              >
                New Recording
              </button>
            </div>
            <video
              src={project.source.mediaUrl}
              controls
              className="w-full rounded-xl border border-zinc-800 bg-black aspect-video"
            />
          </div>
        )}
      </main>
    </div>
  );
}
