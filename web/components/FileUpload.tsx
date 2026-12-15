"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { useAuth } from "@clerk/nextjs";
import { API_BASE } from "../lib/api-base";

type JobStatus = "queued" | "uploading" | "processing" | "completed" | "failed";

interface UploadTask {
  id: string;
  file: File | null;
  filename: string;
  status: JobStatus;
  progress: number;
  jobId: string | null;
  error: string | null;
  youtubeUrl?: string;
}

function youtubeWatchUrl(value: string): string | null {
  try {
    const input = value.trim();
    const url = new URL(input.includes("://") ? input : `https://${input}`);
    if (!["http:", "https:"].includes(url.protocol) || url.username || url.password || url.port) return null;
    let videoId: string | null = null;
    if (url.hostname === "youtu.be") {
      videoId = /^\/([\w-]{11})\/?$/.exec(url.pathname)?.[1] ?? null;
    } else if (["youtube.com", "www.youtube.com", "m.youtube.com"].includes(url.hostname)) {
      videoId = url.pathname === "/watch" || url.pathname === "/watch/"
        ? url.searchParams.get("v")
        : /^\/(?:shorts|live|embed|v)\/([\w-]{11})\/?$/.exec(url.pathname)?.[1] ?? null;
    }
    return videoId && /^[\w-]{11}$/.test(videoId) ? `https://www.youtube.com/watch?v=${videoId}` : null;
  } catch {
    return null;
  }
}

export default function FileUpload({
  mode = "card",
  uploadedFiles,
  setUploadedFiles,
  selectedFiles,
  setSelectedFiles,
  onFileClick,
  onIndexed,
}: {
  mode?: "sidebar" | "card";
  uploadedFiles: string[];
  setUploadedFiles: React.Dispatch<React.SetStateAction<string[]>>;
  selectedFiles: string[];
  setSelectedFiles: React.Dispatch<React.SetStateAction<string[]>>;
  /** Called when user clicks the preview icon on an indexed file */
  onFileClick?: (filename: string) => void;
  onIndexed?: (filename: string) => void;
}) {
  const { getToken, isLoaded, userId } = useAuth();
  
  const [activeTab, setActiveTab] = useState<"files" | "paste" | "youtube">("files");
  const [pasteTitle, setPasteTitle] = useState("");
  const [pasteText, setPasteText] = useState("");
  const [ytUrl, setYtUrl] = useState("");
  const [ytTranscript, setYtTranscript] = useState("");
  const [showTranscript, setShowTranscript] = useState(false);
  const [youtubeError, setYoutubeError] = useState("");
  const transcriptVideoUrl = showTranscript ? youtubeWatchUrl(ytUrl) : null;
  const [isSubmittingYt, setIsSubmittingYt] = useState(false);

  const [uploadTasks, setUploadTasks] = useState<UploadTask[]>([]);
  const [isLoadingFiles, setIsLoadingFiles] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const fetchUploadedFiles = useCallback(async () => {
    if (!userId) return;
    setIsLoadingFiles(true);
    try {
      const token = await getToken();
      const headers: Record<string, string> = {};
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
      const response = await fetch(`${API_BASE}/upload/files`, { headers });
      if (response.ok) {
        const data = await response.json();
        const files = data.files || [];
        setUploadedFiles(files);
        // Automatically select all files by default if none are currently selected
        setSelectedFiles(prev => {
          if (prev.length === 0 && files.length > 0) {
            return files;
          }
          return prev;
        });
      }
    } catch (err) {
      console.error("Error fetching files:", err);
    } finally {
      setIsLoadingFiles(false);
    }
  }, [userId, getToken, setUploadedFiles, setSelectedFiles]);

  useEffect(() => {
    if (isLoaded && userId) {
      const load = setTimeout(fetchUploadedFiles, 0);
      return () => clearTimeout(load);
    }
  }, [isLoaded, userId, fetchUploadedFiles]);

  // Update specific task state helper
  const updateTaskStatus = (id: string, updates: Partial<UploadTask>) => {
    setUploadTasks((prev) =>
      prev.map((t) => (t.id === id ? { ...t, ...updates } : t))
    );
  };

  // Poll background job status for a task
  const pollTaskStatus = useCallback(async (taskId: string, jobId: string) => {
    const poll = async () => {
      try {
        const token = await getToken();
        const headers: Record<string, string> = {};
        if (token) {
          headers["Authorization"] = `Bearer ${token}`;
        }
        const response = await fetch(`${API_BASE}/upload/status/${jobId}`, { headers });
        if (!response.ok) throw new Error("Failed to fetch status");

        const data = await response.json();
        
        if (data.status === "processing" || data.status === "pending") {
          updateTaskStatus(taskId, {
            status: "processing",
            progress: data.status === "processing" ? 75 : 40,
          });
          setTimeout(poll, 2000);
        } else if (data.status === "completed") {
          updateTaskStatus(taskId, {
            status: "completed",
            progress: 100,
            filename: data.filename,
          });
          // Refresh catalog
          fetchUploadedFiles();
          // Automatically add new file to selection
          setSelectedFiles((prev) => 
            prev.includes(data.filename) ? prev : [...prev, data.filename]
          );
          onIndexed?.(data.filename);
        } else if (data.status === "failed") {
          updateTaskStatus(taskId, {
            status: "failed",
            progress: 0,
            error: data.error || "Processing failed",
          });
        }
      } catch (err) {
        console.error("Polling error:", err);
        updateTaskStatus(taskId, {
          status: "failed",
          progress: 0,
          error: err instanceof Error ? err.message : "Polling failed",
        });
      }
    };

    poll();
  }, [getToken, fetchUploadedFiles, setSelectedFiles, onIndexed]);

  // Upload file pipeline runner
  const uploadFileTask = useCallback(async (task: UploadTask) => {
    if (task.jobId) {
      updateTaskStatus(task.id, { status: "processing", progress: 40 });
      pollTaskStatus(task.id, task.jobId);
      return;
    }

    updateTaskStatus(task.id, { status: "uploading", progress: 15 });

    if (!task.file) {
      updateTaskStatus(task.id, { status: "failed", error: "No file provided" });
      return;
    }

    const formData = new FormData();
    formData.append("file", task.file);

    try {
      const token = await getToken();
      const headers: Record<string, string> = {};
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
      const response = await fetch(`${API_BASE}/upload`, {
        method: "POST",
        headers,
        body: formData,
      });

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || "Upload failed");
      }

      const data = await response.json();
      
      if (data.status === "cached") {
        const indexedFilename = data.filename || task.filename;
        updateTaskStatus(task.id, {
          filename: indexedFilename,
          status: "completed",
          progress: 100,
          jobId: null,
        });
        fetchUploadedFiles();
        // Automatically add cached file to selection
        setSelectedFiles((prev) => 
          prev.includes(indexedFilename) ? prev : [...prev, indexedFilename]
        );
        onIndexed?.(indexedFilename);
      } else {
        updateTaskStatus(task.id, {
          status: "processing",
          progress: 40,
          jobId: data.job_id,
        });
        pollTaskStatus(task.id, data.job_id);
      }
    } catch (err) {
      updateTaskStatus(task.id, {
        status: "failed",
        progress: 0,
        error: err instanceof Error ? err.message : "Upload failed",
      });
    }
  }, [getToken, pollTaskStatus, fetchUploadedFiles, setSelectedFiles, onIndexed]);

  // Find the active task (uploading or processing)
  const activeTask = uploadTasks.find(
    (t) => t.status === "uploading" || t.status === "processing"
  );
  // Find the next queued task
  const nextTask = uploadTasks.find((t) => t.status === "queued");

  // Effect to automatically run the queue sequentially
  useEffect(() => {
    if (!activeTask && nextTask) {
      const start = setTimeout(() => uploadFileTask(nextTask), 0);
      return () => clearTimeout(start);
    }
  }, [uploadTasks, activeTask, nextTask, uploadFileTask]);

  const handleFilesSelected = (files: FileList) => {
    const newTasks: UploadTask[] = [];
    for (let i = 0; i < files.length; i++) {
      const file = files[i];
      if (file.size > 50 * 1024 * 1024) {
        alert(`File ${file.name} exceeds 50MB limit`);
        continue;
      }
      
      const isPdf = file.type === "application/pdf" || file.name.endsWith(".pdf");
      const isTxt = file.type === "text/plain" || file.name.endsWith(".txt");
      const isDocx = file.name.endsWith(".docx");
      const isPptx = file.name.endsWith(".pptx");
      if (!isPdf && !isTxt && !isDocx && !isPptx) {
        alert(`Only PDF, TXT, DOCX, and PPTX files are allowed. Skipped ${file.name}`);
        continue;
      }
      
      const taskId = `${file.name}-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
      newTasks.push({
        id: taskId,
        file,
        filename: file.name,
        status: "queued",
        progress: 0,
        jobId: null,
        error: null,
      });
    }

    if (newTasks.length > 0) {
      setUploadTasks((prev) => [...prev, ...newTasks]);
    }
  };

  const handlePasteSubmit = (title: string, text: string) => {
    if (!title.trim()) {
      alert("Please enter a title for your pasted text.");
      return;
    }
    if (!text.trim()) {
      alert("Please paste some text content.");
      return;
    }

    let filename = title.trim();
    if (!filename.toLowerCase().endsWith(".txt")) {
      filename += ".txt";
    }

    const blob = new Blob([text], { type: "text/plain" });
    const file = new File([blob], filename, { type: "text/plain" });

    const taskId = `${filename}-${Date.now()}-${Math.random().toString(36).substr(2, 9)}`;
    const newTask: UploadTask = {
      id: taskId,
      file,
      filename,
      status: "queued",
      progress: 0,
      jobId: null,
      error: null,
    };

    setUploadTasks((prev) => [...prev, newTask]);
  };

  const handleYoutubeSubmit = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const url = ytUrl.trim();
    const transcript = ytTranscript.trim();
    if (!url || (showTranscript && !transcript) || isSubmittingYt) return;

    setIsSubmittingYt(true);
    setYoutubeError("");
    try {
      const token = await getToken();
      const response = await fetch(`${API_BASE}/upload/youtube`, {
        method: "POST",
        headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
        body: JSON.stringify({ url, ...(showTranscript ? { transcript } : {}) }),
      });
      if (!response.ok) {
        const error = await response.json().catch(() => null);
        throw new Error(typeof error?.detail === "string" ? error.detail : "Could not start the import. Please try again.");
      }

      const data = await response.json();
      setUploadTasks((previous) => [...previous, {
        id: `youtube-${data.job_id}`,
        filename: data.filename,
        status: "queued",
        progress: 0,
        file: null,
        jobId: data.job_id,
        error: null,
        youtubeUrl: showTranscript ? undefined : url,
      }]);
      setYtUrl("");
      setYtTranscript("");
      setShowTranscript(false);
    } catch (error) {
      setYoutubeError(error instanceof Error ? error.message : "Could not start the import.");
    } finally {
      setIsSubmittingYt(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const files = e.target.files;
    if (files) {
      handleFilesSelected(files);
    }
    e.currentTarget.value = "";
  };

  const handleDrop = (e: React.DragEvent) => {
    e.preventDefault();
    const files = e.dataTransfer.files;
    if (files) {
      handleFilesSelected(files);
    }
  };

  const handleDeleteFile = async (file: string) => {
    if (
      !confirm(
        `Are you sure you want to permanently delete "${file}"? This will delete all related chat sessions.`
      )
    ) {
      return;
    }
    try {
      const token = await getToken();
      const headers: Record<string, string> = {};
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
      const response = await fetch(
        `${API_BASE}/upload/files/${encodeURIComponent(file)}`,
        {
          method: "DELETE",
          headers,
        }
      );

      if (!response.ok) {
        const error = await response.json();
        throw new Error(error.detail || "Delete failed");
      }

      // Remove from selected files list if it was selected
      setSelectedFiles((prev) => prev.filter((f) => f !== file));
      // Refresh documents catalog
      fetchUploadedFiles();
    } catch (err) {
      alert(err instanceof Error ? err.message : "Failed to delete file");
    }
  };

  const handleToggleFile = (file: string) => {
    setSelectedFiles((prev) =>
      prev.includes(file)
        ? prev.filter((f) => f !== file)
        : [...prev, file]
    );
  };

  const handleSelectAll = () => {
    setSelectedFiles(uploadedFiles);
  };

  const handleDeselectAll = () => {
    setSelectedFiles([]);
  };

  const clearTask = (id: string) => {
    setUploadTasks((prev) => prev.filter((t) => t.id !== id));
  };

  const clearAllTasks = () => {
    setUploadTasks([]);
  };

  return (
    <div className={`w-full ${mode === "sidebar" ? "space-y-3" : "bg-surface backdrop-blur-md rounded-2xl p-6 border border-border-subtle shadow-xl space-y-5"}`}>
      {mode === "sidebar" ? (
        <div className="flex items-center justify-between">
          <h3 className="text-[10px] font-bold text-muted uppercase tracking-wider flex items-center gap-2">
            <svg className="w-3.5 h-3.5 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
            </svg>
            Workspace Documents
          </h3>
        </div>
      ) : (
        <div>
          <h2 className="text-xl font-bold text-foreground flex items-center gap-2">
            <svg className="w-5 h-5 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
            </svg>
            Documents
          </h2>
          <p className="text-muted text-xs mt-1">Upload files to populate your knowledge base.</p>
        </div>
      )}

      {/* Tabs Menu */}
      <div className="flex border-b border-border-subtle text-[11px] font-semibold">
        <button
          onClick={() => setActiveTab("files")}
          className={`flex-1 pb-1.5 text-center border-b-2 transition-all cursor-pointer ${
            activeTab === "files"
              ? "border-accent text-foreground"
              : "border-transparent text-muted hover:text-foreground"
          }`}
        >
          Files
        </button>
        <button
          onClick={() => setActiveTab("paste")}
          className={`flex-1 pb-1.5 text-center border-b-2 transition-all cursor-pointer ${
            activeTab === "paste"
              ? "border-accent text-foreground"
              : "border-transparent text-muted hover:text-foreground"
          }`}
        >
          Paste Text
        </button>
        <button
          onClick={() => setActiveTab("youtube")}
          className={`flex-1 pb-1.5 text-center border-b-2 transition-all cursor-pointer ${
            activeTab === "youtube"
              ? "border-accent text-foreground"
              : "border-transparent text-muted hover:text-foreground"
          }`}
        >
          YouTube
        </button>
      </div>

      {/* Tab Contents */}
      {activeTab === "files" && (
        <div
          className={`border border-dashed border-border-subtle rounded-xl text-center cursor-pointer hover:border-accent/50 hover:bg-accent-soft/40 transition-all duration-300 group ${
            mode === "sidebar" ? "p-4" : "p-8"
          }`}
          onClick={() => fileInputRef.current?.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={handleDrop}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".pdf,.txt,.docx,.pptx"
            multiple
            className="hidden"
            onChange={handleFileChange}
          />
          <div className="space-y-2">
            {mode !== "sidebar" && (
              <div className="w-12 h-12 rounded-xl bg-surface-2 flex items-center justify-center mx-auto border border-border-subtle group-hover:border-accent/40 group-hover:bg-accent-soft transition-all duration-300">
                <svg className="w-6 h-6 text-muted group-hover:text-accent transition-colors" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
                </svg>
              </div>
            )}
            <div className="text-muted flex items-center justify-center gap-2">
              {mode === "sidebar" && (
                <svg className="w-4 h-4 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
                </svg>
              )}
              <span className="font-semibold text-xs group-hover:text-foreground transition-colors">
                {mode === "sidebar" ? "Upload PDF / TXT / DOCX / PPTX" : "Select PDF / TXT / DOCX / PPTX or Drag & Drop"}
              </span>
            </div>
            {mode !== "sidebar" && <p className="text-xs text-muted/70">Max file size 50MB per file</p>}
          </div>
        </div>
      )}

      {activeTab === "paste" && (
        <div className="space-y-2 bg-surface-2/40 p-1 rounded-xl">
          <input
            type="text"
            placeholder="Document Title (e.g. notes.txt)"
            value={pasteTitle}
            onChange={(e) => setPasteTitle(e.target.value)}
            className="w-full px-3 py-2 bg-surface-2 border border-border-subtle rounded-xl focus:outline-none focus:ring-1 focus:ring-accent/50 focus:border-accent text-xs text-foreground placeholder-muted transition-all"
          />
          <textarea
            placeholder="Paste your text context here..."
            value={pasteText}
            onChange={(e) => setPasteText(e.target.value)}
            rows={mode === "sidebar" ? 4 : 6}
            className="w-full px-3 py-2 bg-surface-2 border border-border-subtle rounded-xl focus:outline-none focus:ring-1 focus:ring-accent/50 focus:border-accent text-xs text-foreground placeholder-muted resize-none font-sans transition-all"
          />
          <button
            onClick={() => {
              handlePasteSubmit(pasteTitle, pasteText);
              setPasteTitle("");
              setPasteText("");
            }}
            disabled={!pasteTitle.trim() || !pasteText.trim()}
            className="w-full py-2 bg-foreground hover:opacity-90 disabled:bg-surface-2 text-background disabled:text-muted rounded-xl text-xs font-bold shadow-md disabled:shadow-none disabled:opacity-60 transition-all cursor-pointer flex items-center justify-center gap-1.5"
          >
            <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M12 4v16m8-8H4" />
            </svg>
            Add Text Context
          </button>
        </div>
      )}

      {activeTab === "youtube" && (
        <form onSubmit={handleYoutubeSubmit} className="space-y-3 rounded-xl border border-border-subtle bg-surface-2/40 p-3 sm:p-4">
          <label htmlFor="youtube-url" className="block text-sm font-medium">YouTube URL</label>
          <input
            id="youtube-url"
            type="text"
            inputMode="url"
            autoComplete="off"
            maxLength={2048}
            value={ytUrl}
            onChange={(event) => setYtUrl(event.target.value)}
            disabled={isSubmittingYt}
            placeholder="https://youtu.be/…"
            className="w-full rounded-xl border border-border-subtle bg-surface px-3 py-2.5 text-base placeholder-muted focus-visible:outline-accent sm:text-sm"
          />
          <button
            type="button"
            aria-expanded={showTranscript}
            onClick={() => setShowTranscript((visible) => !visible)}
            disabled={isSubmittingYt}
            className="min-h-10 rounded-md px-1 text-sm font-medium text-accent underline underline-offset-2"
          >
            {showTranscript ? "Import automatically instead" : "Paste a transcript instead"}
          </button>
          {showTranscript && (
            <div className="space-y-2">
              <label htmlFor="youtube-transcript" className="block text-sm font-medium">Transcript</label>
              <p id="transcript-help" className="text-sm text-muted">
                Use <strong>Show transcript</strong> in the video description, then copy the text and timestamps here.
              </p>
              {transcriptVideoUrl && (
                <a href={transcriptVideoUrl} target="_blank" rel="noopener noreferrer"
                  className="inline-flex min-h-10 items-center rounded-md border border-border-subtle bg-surface px-3 text-sm font-medium text-accent hover:bg-accent-soft">
                  Open video on YouTube
                </a>
              )}
              <textarea
                id="youtube-transcript"
                aria-describedby="transcript-help"
                rows={5}
                maxLength={150000}
                value={ytTranscript}
                disabled={isSubmittingYt}
                onChange={(event) => setYtTranscript(event.target.value)}
                className="w-full resize-y rounded-xl border border-border-subtle bg-surface p-3 text-base focus-visible:outline-accent sm:text-sm"
              />
            </div>
          )}
          {youtubeError && <p role="alert" className="wrap-anywhere text-sm text-danger">{youtubeError}</p>}
          <button
            type="submit"
            disabled={isSubmittingYt || !ytUrl.trim() || (showTranscript && !ytTranscript.trim())}
            className="min-h-11 w-full rounded-xl bg-accent px-3 text-sm font-semibold text-accent-foreground hover:bg-accent-strong disabled:bg-surface-2 disabled:text-muted"
          >
            {isSubmittingYt ? "Starting import…" : showTranscript ? "Index transcript" : "Import video"}
          </button>
        </form>
      )}

      {/* Upload Tasks Queue List */}
      {uploadTasks.length > 0 && (
        <div className="space-y-2 bg-surface-2/40 p-3 rounded-xl border border-border-subtle">
          <div className="flex items-center justify-between mb-1.5">
            <span className="text-[10px] font-bold text-muted uppercase tracking-wider">
              Upload Queue ({uploadTasks.filter(t => t.status === "completed").length}/{uploadTasks.length})
            </span>
            <button
              onClick={clearAllTasks}
              className="text-[9px] font-semibold text-muted hover:text-foreground transition-colors cursor-pointer"
            >
              Clear All
            </button>
          </div>
          <div className="space-y-2 max-h-48 overflow-y-auto pr-1">
            {uploadTasks.map((task) => (
              <div key={task.id} className="p-2.5 bg-surface border border-border-subtle rounded-xl space-y-2 relative">
                <div className="flex items-center justify-between gap-2 min-w-0">
                  <div className="flex items-center gap-2 min-w-0">
                    <svg className="w-3.5 h-3.5 text-accent flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                    </svg>
                    <span className="text-[11px] text-foreground font-semibold truncate">{task.filename}</span>
                  </div>
                  
                  <button
                    onClick={() => clearTask(task.id)}
                    className="text-muted hover:text-foreground w-4 h-4 rounded hover:bg-surface-2 flex items-center justify-center transition-colors cursor-pointer"
                    title="Remove"
                  >
                    <svg className="w-3 h-3" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M6 18L18 6M6 6l12 12" />
                    </svg>
                  </button>
                </div>

                <div className="flex items-center justify-between text-[9px] font-medium">
                  <span className={`font-semibold ${
                    task.status === "completed" ? "text-emerald-500" :
                    task.status === "failed" ? "text-rose-500" :
                    task.status === "uploading" ? "text-accent" :
                    task.status === "processing" ? "text-amber-500" : "text-muted"
                  }`}>
                    {task.status === "completed" && "Indexed"}
                    {task.status === "failed" && "Failed — see details"}
                    {task.status === "uploading" && "Uploading…"}
                    {task.status === "processing" && "Processing — parsing & indexing…"}
                    {task.status === "queued" && "Queued"}
                  </span>
                  <span className="text-muted">{task.progress}%</span>
                </div>

                <div className="w-full bg-surface-2 rounded-full h-1 overflow-hidden">
                  <div
                    className={`h-1 rounded-full transition-all duration-350 ${
                      task.status === "completed" ? "bg-emerald-500 shadow-[0_0_10px_rgba(16,185,129,0.5)]" :
                      task.status === "failed" ? "bg-rose-500 shadow-[0_0_10px_rgba(244,63,94,0.5)]" :
                      task.status === "uploading" ? "bg-accent shadow-[0_0_10px_var(--accent-glow)] animate-pulse" :
                      task.status === "processing" ? "bg-amber-500 shadow-[0_0_10px_rgba(245,158,11,0.5)] animate-pulse" : "bg-surface-2"
                    }`}
                    style={{ width: `${task.progress}%` }}
                  />
                </div>

                {task.error && (
                  <div className="wrap-anywhere rounded-lg border border-danger/20 bg-danger/10 p-2 text-xs leading-relaxed text-danger">
                    {task.error}
                    {task.youtubeUrl && (
                      <button type="button" className="mt-1 block min-h-9 font-semibold underline underline-offset-2" onClick={() => {
                        setYtUrl(task.youtubeUrl ?? "");
                        setActiveTab("youtube");
                        setShowTranscript(true);
                        requestAnimationFrame(() => document.getElementById("youtube-transcript")?.focus());
                      }}>
                        Paste transcript
                      </button>
                    )}
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Uploaded files catalog */}
      <div className={mode === "sidebar" ? "border-t border-border-subtle pt-3" : "border-t border-border-subtle pt-6"}>
        <div className="flex items-center justify-between mb-2">
          <h4 className="text-[10px] font-bold text-muted uppercase tracking-wider">Indexed sources</h4>
          {uploadedFiles.length > 0 && (
            <div className="flex items-center gap-1.5">
              <button
                onClick={handleSelectAll}
                className="text-[9px] text-accent hover:text-accent-strong font-bold transition-colors cursor-pointer"
              >
                All
              </button>
              <span className="text-border-subtle text-[8px] font-bold">|</span>
              <button
                onClick={handleDeselectAll}
                className="text-[9px] text-muted hover:text-foreground font-bold transition-colors cursor-pointer"
              >
                None
              </button>
            </div>
          )}
        </div>
        {isLoadingFiles ? (
          <div className="text-muted text-xs py-1">Loading files...</div>
        ) : uploadedFiles.length === 0 ? (
          <p className="text-muted text-xs italic">No sources indexed yet.</p>
        ) : (
          <div className={`${mode === "sidebar" ? "max-h-36" : "max-h-48"} overflow-y-auto space-y-1.5 pr-1`}>
            {uploadedFiles.map((file, idx) => {
              const isSelected = selectedFiles.includes(file);
              return (
                <div
                  key={idx}
                  onClick={() => handleToggleFile(file)}
                  className={`flex items-center justify-between p-2 rounded-xl transition-all cursor-pointer border ${
                    isSelected
                      ? "bg-accent-soft hover:bg-accent-soft border-accent/25"
                      : "bg-surface-2/40 hover:bg-surface-2 border-border-subtle opacity-70 hover:opacity-100"
                  }`}
                >
                  <div className="flex items-center gap-2.5 min-w-0">
                    <div className={`w-4 h-4 rounded flex items-center justify-center border transition-all ${
                      isSelected
                        ? "bg-accent border-accent text-accent-foreground shadow-[0_0_8px_var(--accent-glow)]"
                        : "border-border-subtle bg-transparent text-transparent"
                    }`}>
                      <svg className="w-2.5 h-2.5 animate-fade-in" fill="none" viewBox="0 0 24 24" stroke="currentColor" strokeWidth={3.5}>
                        <path strokeLinecap="round" strokeLinejoin="round" d="M5 13l4 4L19 7" />
                      </svg>
                    </div>
                    <span className={`text-[11px] font-medium truncate ${isSelected ? "text-foreground" : "text-muted"}`}>
                      {file}
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 flex-shrink-0">
                    <span className={`text-[9px] px-1.5 py-0.2 rounded-full font-bold border transition-all ${
                      isSelected
                        ? "text-emerald-500 bg-emerald-500/10 border-emerald-500/20"
                        : "text-muted bg-surface-2 border-border-subtle"
                    }`}>
                      {isSelected ? "In chat" : "Indexed"}
                    </span>
                    {/* Preview PDF button */}
                    {onFileClick && (
                      <button
                        onClick={(e) => {
                          e.stopPropagation();
                          onFileClick(file);
                        }}
                        className="text-muted hover:text-accent w-5 h-5 rounded hover:bg-accent-soft flex items-center justify-center transition-colors cursor-pointer"
                        title="Open source"
                      >
                        <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M15 12a3 3 0 11-6 0 3 3 0 016 0z" />
                          <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M2.458 12C3.732 7.943 7.523 5 12 5c4.478 0 8.268 2.943 9.542 7-1.274 4.057-5.064 7-9.542 7-4.477 0-8.268-2.943-9.542-7z" />
                        </svg>
                      </button>
                    )}
                    <button
                      onClick={(e) => {
                        e.stopPropagation();
                        handleDeleteFile(file);
                      }}
                      className="text-muted hover:text-rose-500 w-5 h-5 rounded hover:bg-rose-500/10 flex items-center justify-center transition-colors cursor-pointer"
                      title="Delete document"
                    >
                      <svg className="w-3.5 h-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                        <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M19 7l-.867 12.142A2 2 0 0116.138 21H7.862a2 2 0 01-1.995-1.858L5 7m5 4v6m4-6v6m1-10V4a1 1 0 00-1-1h-4a1 1 0 00-1 1v3M4 7h16" />
                      </svg>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
