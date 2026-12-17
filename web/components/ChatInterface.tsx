"use client";

import { useState, useRef, useEffect, useCallback } from "react";
import { useAuth } from "@clerk/nextjs";
import { motion, useReducedMotion } from "framer-motion";
import { ArrowUp, Check, NotebookPen, Pencil, X } from "lucide-react";
import { API_BASE } from "../lib/api-base";
import { CHAT_STREAM_TYPE, readChatStream } from "../lib/chat-stream";
import { chatSourceFiles, conversationQuestions, questionKey } from "../lib/follow-up";
import NotesBoard from "./NotesBoard";
import MarkdownRenderer from "./MarkdownRenderer";
import FileUpload from "./FileUpload";
import PdfViewerPanel, { type Citation } from "./PdfViewerPanel";

interface Message {
  role: "user" | "assistant";
  content: string;
}

interface ChatSession {
  id: string;
  title: string;
  filename: string | null;
  created_at: string;
}

const HISTORY_UNAVAILABLE = "Chat history is temporarily unavailable. Please try again.";

export default function ChatInterface() {
  const { getToken, isLoaded, userId } = useAuth();
  const reduceMotion = useReducedMotion();

  const [sessions, setSessions] = useState<ChatSession[]>([]);
  const [currentSessionId, setCurrentSessionId] = useState<string | null>(null);
  const [uploadedFiles, setUploadedFiles] = useState<string[]>([]);
  const [sourceSelections, setSourceSelections] = useState<Record<string, string[] | null>>({});
  const [historySession, setHistorySession] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [question, setQuestion] = useState("");
  const [indexRevision, setIndexRevision] = useState(0);
  const [documentQuestions, setDocumentQuestions] = useState<{ scope: string; topics: Record<string, string[]> }>();
  const [seenQuestions, setSeenQuestions] = useState<Record<string, string[]>>({});
  const [isLoading, setIsLoading] = useState(false);
  const [isStreaming, setIsStreaming] = useState(false);
  const [isLoadingSessions, setIsLoadingSessions] = useState(false);
  const [isLoadingMessages, setIsLoadingMessages] = useState(false);
  const [isCreatingSession, setIsCreatingSession] = useState(false);
  const [activeCitation, setActiveCitation] = useState<Citation | null>(null);
  const [storageMessage, setStorageMessage] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState<string | null>(null);
  const [isRenaming, setIsRenaming] = useState(false);

  // Layout state for the restructured, decluttered workspace shell
  const [isSidebarOpen, setIsSidebarOpen] = useState<boolean | null>(null);
  const [isSourcesOpen, setIsSourcesOpen] = useState(false);
  const [board, setBoard] = useState<{ capture?: { text: string; source: string } } | null>(null);

  const messagesEndRef = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const followMessages = useRef(true);

  const scrollToBottom = () => {
    if (followMessages.current) messagesEndRef.current?.scrollIntoView({ behavior: "instant" });
  };

  useEffect(() => {
    scrollToBottom();
  }, [messages]);

  const hasLoadedInitialRef = useRef(false);
  const isSendingRef = useRef(false);

  // Fetch all sessions for the authenticated user
  const fetchSessions = useCallback(async () => {
    if (!userId) return;
    try {
      const token = await getToken();
      const headers: Record<string, string> = {};
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
      const response = await fetch(`${API_BASE}/chat/sessions`, { headers });
      if (response.status === 503) setStorageMessage(HISTORY_UNAVAILABLE);
      if (response.ok) {
        const data = await response.json();
        setSessions(data || []);
      }
    } catch (err) {
      console.error("Error fetching sessions:", err);
    }
  }, [userId, getToken]);

  // Load sessions on mount and auto-select the first one only once
  useEffect(() => {
    if (isLoaded && userId) {
      const loadInitialSessions = async () => {
        setIsLoadingSessions(true);
        try {
          const token = await getToken();
          const headers: Record<string, string> = {};
          if (token) {
            headers["Authorization"] = `Bearer ${token}`;
          }
          const response = await fetch(`${API_BASE}/chat/sessions`, { headers });
          if (response.status === 503) setStorageMessage(HISTORY_UNAVAILABLE);
          if (response.ok) {
            const data = await response.json();
            setSessions(data || []);
            
            if (!hasLoadedInitialRef.current) {
              hasLoadedInitialRef.current = true;
              if (data && data.length > 0) {
                setCurrentSessionId(data[0].id);
              }
            }
          }
        } catch (err) {
          console.error("Error fetching initial sessions:", err);
        } finally {
          setIsLoadingSessions(false);
        }
      };
      loadInitialSessions();
    }
  }, [isLoaded, userId, getToken]);

  // Load messages whenever active session changes
  useEffect(() => {
    if (isSendingRef.current) return;

    if (isLoaded && userId && currentSessionId) {
      const controller = new AbortController();
      const fetchMessages = async () => {
        setIsLoadingMessages(true);
        try {
          const token = await getToken();
          const headers: Record<string, string> = {};
          if (token) {
            headers["Authorization"] = `Bearer ${token}`;
          }
          const response = await fetch(`${API_BASE}/chat/sessions/${currentSessionId}/messages`, { headers, signal: controller.signal });
          if (response.status === 503) setStorageMessage(HISTORY_UNAVAILABLE);
          if (response.ok) {
            const data: Message[] = await response.json();
            if (!controller.signal.aborted) {
              setMessages(data.map(({ role, content }) => ({ role, content })));
              setHistorySession(currentSessionId);
            }
          }
        } catch (err) {
          if (!controller.signal.aborted) console.error("Error fetching messages:", err);
        } finally {
          if (!controller.signal.aborted) setIsLoadingMessages(false);
        }
      };
      fetchMessages();
      return () => controller.abort();
    }
  }, [currentSessionId, isLoaded, userId, getToken]);

  // Create a new session manually
  const handleCreateSession = async (title: string = "New Conversation", files: string[] = []) => {
    if (isCreatingSession || !userId) return null;
    setIsCreatingSession(true);
    try {
      const token = await getToken();
      const headers: Record<string, string> = {
        "Content-Type": "application/json",
      };
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }
      const response = await fetch(`${API_BASE}/chat/sessions`, {
        method: "POST",
        headers,
        body: JSON.stringify({ title, filename: files[0] ?? null }),
      });
      if (response.ok) {
        const data = await response.json();
        setSessions((prev) => [data, ...prev]);
        const newScope = JSON.stringify(["docify-chat-sources", userId, data.id]);
        setSourceSelections((current) => ({ ...current, [newScope]: files }));
        try { sessionStorage.setItem(newScope, JSON.stringify(files)); } catch { /* optional storage */ }
        setMessages([]);
        setHistorySession(data.id);
        setCurrentSessionId(data.id);
        setStorageMessage(null);
        return data;
      }
      setStorageMessage(response.status === 503 ? HISTORY_UNAVAILABLE : "Could not create a chat session. Please try again.");
    } catch (err) {
      console.error("Error creating session:", err);
      setStorageMessage("Could not create a chat session. Please try again.");
    } finally {
      setIsCreatingSession(false);
    }
    return null;
  };

  const sendMessage = async (overrideQuestion?: string) => {
    const questionToSend = overrideQuestion || question;
    if (!questionToSend.trim() || isSendingRef.current || historyPending || isLoadingMessages || isCreatingSession || isRenaming) return;

    let sessionId = currentSessionId;
    setStorageMessage(null);
    if (!overrideQuestion) {
      setQuestion("");
    }
    setIsLoading(true);
    setIsStreaming(false);
    isSendingRef.current = true;
    followMessages.current = true;

    try {
      const token = await getToken();
      
      // Auto-create session if none active
      if (!sessionId) {
        const title = questionToSend.slice(0, 30) + (questionToSend.length > 30 ? "..." : "");
        const newSession = await handleCreateSession(title, selectedFiles);
        if (!newSession) {
          if (!overrideQuestion) setQuestion(questionToSend);
          return;
        }
        sessionId = newSession.id;
      }

      // Add user message to state
      const userMessage: Message = { role: "user", content: questionToSend };
      setMessages((prev) => [...prev, userMessage]);

      const headers: Record<string, string> = {
        "Content-Type": "application/json",
        Accept: CHAT_STREAM_TYPE,
      };
      if (token) {
        headers["Authorization"] = `Bearer ${token}`;
      }

      const response = await fetch(`${API_BASE}/chat`, {
        method: "POST",
        headers,
        body: JSON.stringify({
          question: questionToSend,
          session_id: sessionId,
          selected_files: selectedFiles,
        }),
      });

      if (response.status === 503) {
        setMessages((prev) => prev.filter((message) => message !== userMessage));
        setQuestion((current) => current || questionToSend);
        setStorageMessage("Chat history is temporarily unavailable. Check the conversation before retrying.");
        return;
      }
      if (response.status === 409) {
        setMessages((prev) => [...prev, {
          role: "assistant",
          content: "A selected document is not indexed yet. Check its upload status and try again.",
        }]);
        return;
      }
      if (response.status === 422 || response.status === 404) {
        const content = response.status === 404
          ? "A selected document is unavailable. Refresh your document list and try again."
          : "Enter a question of up to 8,000 characters and select at most 50 valid documents.";
        setMessages((prev) => [...prev, { role: "assistant", content }]);
        return;
      }
      if (!response.ok) throw new Error("Failed to get response");
      if (userId && suggestions.length) {
        const key = JSON.stringify(["docify-chat-follow-ups", userId, sessionId]);
        const seen = [...new Set([...(seenQuestions[suggestionScope ?? ""] ?? []), ...suggestions.map(questionKey)])];
        setSeenQuestions((current) => ({ ...current, [key]: seen }));
        try { sessionStorage.setItem(key, JSON.stringify(seen)); } catch { /* optional storage */ }
      }

      let assistantMessage = "";

      // Append blank message for assistant
      setMessages((prev) => [...prev, { role: "assistant", content: "" }]);

      await readChatStream(response, (delta) => {
        if (!assistantMessage) {
          setIsLoading(false);
          setIsStreaming(true);
        }

        assistantMessage += delta;
        const content = assistantMessage;
        setMessages((prev) => [
          ...prev.slice(0, -1),
          { role: "assistant", content },
        ]);
      });
    } catch (err) {
      console.error("Error sending message:", err);
      setMessages(messages);
      setQuestion((current) => current || questionToSend);
      setStorageMessage("The reply could not be confirmed. Reopen this conversation to check history before retrying.");
    } finally {
      setIsLoading(false);
      setIsStreaming(false);
      isSendingRef.current = false;
      // Refresh sessions to pull updated title (if auto-created)
      fetchSessions();
    }
  };

  const busy = isLoading || isStreaming || isCreatingSession || isRenaming;
  const historyPending = currentSessionId !== historySession && currentSessionId !== null;
  const sourceScope = userId ? JSON.stringify(["docify-chat-sources", userId, currentSessionId]) : null;
  const suggestionScope = userId ? JSON.stringify(["docify-chat-follow-ups", userId, currentSessionId]) : null;
  const activeMessages = historyPending ? [] : messages;
  const rememberedSources = sourceScope ? sourceSelections[sourceScope] : undefined;
  const sessionFile = sessions.find(({ id }) => id === currentSessionId)?.filename;
  const selectedFiles = chatSourceFiles(uploadedFiles, rememberedSources, activeMessages, sessionFile);
  const fileScope = JSON.stringify([suggestionScope, selectedFiles, indexRevision]);
  const topics = documentQuestions?.scope === fileScope ? documentQuestions.topics : {};
  const suggestions = suggestionScope && !historyPending && seenQuestions[suggestionScope]
    ? conversationQuestions(selectedFiles, topics, activeMessages, seenQuestions[suggestionScope])
    : [];

  function setSelectedFiles(update: React.SetStateAction<string[]>) {
    if (!sourceScope) return;
    setSourceSelections((current) => {
      const previous = current[sourceScope] ?? selectedFiles;
      const next = typeof update === "function" ? update(previous) : update;
      return { ...current, [sourceScope]: next };
    });
  }

  useEffect(() => {
    for (const [key, files] of Object.entries(sourceSelections)) {
      if (files === null) continue;
      try { sessionStorage.setItem(key, JSON.stringify(files)); } catch { /* optional storage */ }
    }
  }, [sourceSelections]);

  useEffect(() => {
    if (!sourceScope || !suggestionScope) return;
    function readList(key: string) {
      try {
        const saved: unknown = JSON.parse(sessionStorage.getItem(key) ?? "null");
        return Array.isArray(saved) ? saved.filter((value): value is string => typeof value === "string") : null;
      } catch { return null; }
    }
    const files = readList(sourceScope);
    const seen = readList(suggestionScope) ?? [];
    queueMicrotask(() => {
      setSourceSelections((current) => sourceScope in current ? current : { ...current, [sourceScope]: files });
      setSeenQuestions((current) => suggestionScope in current ? current : { ...current, [suggestionScope]: seen });
    });
  }, [sourceScope, suggestionScope]);

  useEffect(() => {
    const [, files] = JSON.parse(fileScope) as [string | null, string[]];
    if (!userId || !files.length || historyPending) return;
    const controller = new AbortController();
    async function loadQuestions() {
      try {
        const token = await getToken();
        if (!token || controller.signal.aborted) return;
        const entries = await Promise.allSettled(files.map(async (file) => {
          const response = await fetch(`${API_BASE}/files/questions?${new URLSearchParams({ filename: file })}`, {
            headers: { Authorization: `Bearer ${token}` },
            signal: controller.signal,
          });
          const data: { topics?: string[] } = response.ok ? await response.json() : {};
          return [file, Array.isArray(data.topics) ? data.topics : []] as const;
        }));
        if (!controller.signal.aborted) {
          setDocumentQuestions({
            scope: fileScope,
            topics: Object.fromEntries(entries.flatMap((entry) => entry.status === "fulfilled" ? [entry.value] : [])),
          });
        }
      } catch {
        // Source-specific suggestions remain available without topic metadata.
      }
    }
    void loadQuestions();
    return () => controller.abort();
  }, [getToken, fileScope, historyPending, userId]);

  const handleIndexed = useCallback(() => {
    setIndexRevision((revision) => revision + 1);
  }, []);

  function fillQuestion(suggestion: string) {
    setQuestion(suggestion);
    composer.current?.focus();
  }

  const renameSession = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const title = editingTitle?.trim();
    if (!title || !currentSessionId || busy) return;
    setIsRenaming(true);
    setStorageMessage(null);
    try {
      const token = await getToken();
      const response = await fetch(`${API_BASE}/chat/sessions/${currentSessionId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${token}` },
        body: JSON.stringify({ title }),
      });
      if (!response.ok) throw new Error("Rename failed");
      const updated: ChatSession = await response.json();
      setSessions((previous) => previous.map((session) => session.id === updated.id ? updated : session));
      setEditingTitle(null);
    } catch {
      setStorageMessage("Could not rename this chat. Please try again.");
    } finally {
      setIsRenaming(false);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent) => {
    if (e.key === "Tab" && !e.shiftKey && !e.altKey && !e.ctrlKey && !e.metaKey
      && !e.nativeEvent.isComposing && !busy && !isLoadingMessages && !question && suggestions[0]) {
      e.preventDefault();
      fillQuestion(suggestions[0]);
      return;
    }
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      sendMessage();
    }
  };

  const handleCitationClick = useCallback(
    (source: string, page: number, text: string) => {
      setActiveCitation({ source, page, text });
    },
    []
  );

  /** Open PDF viewer at page 1 when an indexed file is clicked from the sidebar */
  const handleFileClick = useCallback((filename: string) => {
    setActiveCitation({ source: filename, page: 1, text: "" });
  }, []);

  const getActiveSessionTitle = () => {
    const active = sessions.find((s) => s.id === currentSessionId);
    return active ? active.title : "New Conversation";
  };

  const selectedCount = selectedFiles.length;
  const indexedCount = uploadedFiles.length;

  return (
    <div className="w-full h-full flex overflow-hidden relative bg-background">

      {/* ── Mobile backdrop for the conversations rail ───────────── */}
      {isSidebarOpen === true && (
        <div
          className="fixed inset-0 z-30 bg-black/25 lg:hidden"
          onClick={() => setIsSidebarOpen(false)}
        />
      )}

      {/* ── Conversations rail (dedicated, collapsible) ──────────── */}
      <aside
        className={`
          z-40 flex h-full flex-col flex-shrink-0 overflow-hidden
          border-r border-border-subtle bg-surface
          transition-[width,transform] duration-300 ease-in-out
          fixed inset-y-0 left-0 w-[min(18rem,88vw)] lg:static lg:inset-auto
          ${isSidebarOpen === null ? "invisible -translate-x-full lg:visible lg:translate-x-0 lg:w-64" : isSidebarOpen
            ? "translate-x-0 lg:w-64"
            : "invisible -translate-x-full lg:translate-x-0 lg:w-0 lg:border-r-0"}
        `}
      >
        <div id="conversation-list" className="flex h-full w-full flex-col lg:w-64">
          {/* New chat */}
          <div className="p-3 flex-shrink-0">
            <button
              onClick={() => {
                handleCreateSession();
                setQuestion("");
                setIsSidebarOpen((o) => (window.innerWidth < 1024 ? false : o));
              }}
              disabled={busy}
              className="w-full flex items-center justify-center gap-2 rounded-xl bg-accent px-4 py-2.5 text-sm font-semibold text-accent-foreground  transition-all hover:bg-accent-strong disabled:opacity-60 disabled:cursor-not-allowed cursor-pointer"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
              </svg>
              New chat
            </button>
          </div>

          {/* Sessions list */}
          <div className="flex-1 flex flex-col min-h-0">
            <div className="px-4 pt-2 pb-1 flex-shrink-0">
              <span className="text-[10px] font-bold text-muted uppercase tracking-wider">Recent</span>
            </div>
            <div className="flex-1 overflow-y-auto px-2 pb-4 space-y-1">
              {isLoadingSessions && sessions.length === 0 ? (
                <div className="text-center text-xs text-muted py-4">Loading sessions...</div>
              ) : sessions.length === 0 ? (
                <div className="text-center text-xs text-muted/70 py-6 italic px-4">No conversations yet. Start one above.</div>
              ) : (
                sessions.map((sess) => (
                  <button
                    key={sess.id}
                    disabled={busy}
                    aria-current={currentSessionId === sess.id ? "true" : undefined}
                    onClick={() => {
                      setEditingTitle(null);
                      setStorageMessage(null);
                      followMessages.current = true;
                      if (sess.id !== currentSessionId) {
                        setMessages([]);
                        setQuestion("");
                        setCurrentSessionId(sess.id);
                      }
                      if (window.innerWidth < 1024) setIsSidebarOpen(false);
                    }}
                    className={`w-full text-left p-2.5 rounded-xl text-xs flex items-center gap-2.5 transition-all truncate border group cursor-pointer ${
                      currentSessionId === sess.id
                        ? "bg-accent-soft text-accent border-accent/30 font-medium"
                        : "bg-transparent text-muted border-transparent hover:bg-surface-2 hover:text-foreground"
                    }`}
                  >
                    <svg className={`w-3.5 h-3.5 flex-shrink-0 ${currentSessionId === sess.id ? "text-accent" : "text-muted/70 group-hover:text-muted"}`} fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M8 12h.01M12 12h.01M16 12h.01M21 12c0 4.418-4.03 8-9 8a9.863 9.863 0 01-4.255-.949L3 20l1.395-3.72C3.512 15.042 3 13.574 3 12c0-4.418 4.03-8 9-8s9 3.582 9 8z" />
                    </svg>
                    <span className="truncate flex-1">{sess.title}</span>
                  </button>
                ))
              )}
            </div>
          </div>

          {/* Account-scoped privacy note */}
          <div className="p-3 border-t border-border-subtle flex-shrink-0">
            <div className="flex items-center gap-2.5 rounded-xl bg-surface-2/50 border border-border-subtle px-3 py-2.5">
              <svg className="w-4 h-4 text-accent flex-shrink-0" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 15v2m-6 4h12a2 2 0 002-2v-6a2 2 0 00-2-2H6a2 2 0 00-2 2v6a2 2 0 002 2zm10-10V7a4 4 0 00-8 0v4h8z" />
              </svg>
              <div className="min-w-0">
                <p className="text-[11px] font-semibold text-foreground leading-tight">Private to your account</p>
                <p className="text-[10px] text-muted leading-tight">
                  Your indexed files and chats stay scoped to your signed-in user.
                </p>
              </div>
            </div>
          </div>
        </div>
      </aside>

      {/* ── Main Chat Column ─────────────────────────────────────── */}
      <div className="flex-1 flex flex-col h-full overflow-hidden bg-background min-w-0">

        {/* Header */}
        <div className="px-4 sm:px-6 py-3 border-b border-border-subtle flex items-center justify-between gap-3 flex-shrink-0">
          <div className="flex items-center gap-2.5 min-w-0">
            <button
              onClick={() => setIsSidebarOpen((open) => !(open ?? window.matchMedia("(min-width: 1024px)").matches))}
              className="flex h-9 w-9 flex-shrink-0 items-center justify-center rounded-xl border border-border-subtle bg-surface text-muted hover:text-foreground hover:bg-surface-2 transition-all cursor-pointer"
              title="Toggle conversations"
              aria-label="Toggle conversations"
              aria-controls="conversation-list"
            >
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M4 6h16M4 12h16M4 18h16" />
              </svg>
            </button>
            {editingTitle !== null ? (
              <form onSubmit={renameSession} className="flex min-w-0 items-center gap-1">
                <input
                  autoFocus
                  aria-label="Chat title"
                  value={editingTitle}
                  maxLength={120}
                  disabled={isRenaming}
                  onChange={(event) => setEditingTitle(event.target.value)}
                  onKeyDown={(event) => {
                    if (event.key === "Escape" && !isRenaming) setEditingTitle(null);
                  }}
                  className="w-[min(12rem,100%)] min-w-0 rounded-lg border border-border-subtle bg-surface px-2 py-1.5 text-sm focus-visible:outline-accent"
                />
                <button type="submit" disabled={isRenaming || !editingTitle.trim()} aria-label="Save title" className="rounded-md p-1.5 hover:bg-surface-2 disabled:opacity-50">
                  <Check size={16} />
                </button>
                <button type="button" disabled={isRenaming} onClick={() => setEditingTitle(null)} aria-label="Cancel rename" className="rounded-md p-1.5 hover:bg-surface-2">
                  <X size={16} />
                </button>
              </form>
            ) : (
              <div className="flex min-w-0 items-center gap-1">
                <h1 className="truncate text-sm font-semibold">{getActiveSessionTitle()}</h1>
                {currentSessionId && (
                  <button disabled={busy} type="button" onClick={() => setEditingTitle(getActiveSessionTitle())} aria-label="Rename chat" title="Rename chat" className="rounded-md p-1.5 text-muted hover:bg-surface-2 hover:text-foreground disabled:opacity-50">
                    <Pencil size={14} />
                  </button>
                )}
              </div>
            )}
          </div>

          <div className="flex items-center gap-2 flex-shrink-0">
            {userId && (
              <button type="button" onClick={() => setBoard({})} aria-label="Open notes board"
                className="inline-flex h-9 items-center gap-2 rounded-md border border-border-subtle px-2.5 text-sm font-medium hover:bg-surface-2">
                <NotebookPen size={15} />
                <span className="hidden sm:inline">Notes</span>
              </button>
            )}
            <button
              onClick={() => setIsSourcesOpen(true)}
              className="inline-flex items-center gap-2 rounded-xl border border-border-subtle bg-surface px-3 py-1.5 text-xs font-semibold text-foreground hover:bg-surface-2 hover:border-accent/40 transition-all cursor-pointer"
              title="Manage sources"
            >
              <svg className="w-4 h-4 text-accent" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
              </svg>
              <span className="hidden sm:inline">Sources</span>
              <span className="inline-flex items-center justify-center min-w-[18px] h-[18px] px-1 rounded-full bg-accent-soft text-accent text-[10px] font-bold border border-accent/30">
                {selectedCount}
              </span>
            </button>
          </div>
        </div>

        {/* Messages Feed */}
        {storageMessage && (
          <p role="alert" className="px-4 py-2 text-sm text-foreground bg-surface-2 border-b border-border-subtle">
            {storageMessage}
          </p>
        )}
        <div
          className="studio-conversation flex-1 overflow-y-auto overscroll-contain p-3 sm:p-6"
          onScroll={({ currentTarget: feed }) => {
            followMessages.current = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 80;
          }}
        >
          {isLoadingMessages ? (
            <div className="h-full flex items-center justify-center flex-col gap-2">
              <div className="w-5 h-5 border-2 border-accent border-t-transparent rounded-full animate-spin" />
              <span className="text-xs text-muted">Loading conversation history...</span>
            </div>
          ) : messages.length === 0 ? (
            <div className="h-full flex flex-col justify-center items-center text-center px-4 max-w-md mx-auto">
              <div className="w-12 h-12 rounded-2xl bg-surface flex items-center justify-center border border-border-subtle mb-4 text-accent shadow-sm">
                <svg className="w-6 h-6" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M8 10h.01M12 10h.01M16 10h.01M9 16H5a2 2 0 01-2-2V6a2 2 0 012-2h14a2 2 0 012 2v8a2 2 0 01-2 2h-5l-5 5v-5z" />
                </svg>
              </div>

              {selectedCount === 0 ? (
                <>
                  <h4 className="text-sm font-semibold text-foreground">
                    {indexedCount ? "Choose sources for this chat" : "Add a source to get started"}
                  </h4>
                  <p className="text-xs text-muted mt-1 mb-6 leading-relaxed">
                    {indexedCount ? "Select the documents you want to use for this conversation."
                      : "Upload a PDF, paste text, or index a YouTube video. Then ask anything about it."}
                  </p>
                  <button
                    onClick={() => setIsSourcesOpen(true)}
                    className="inline-flex items-center gap-2 rounded-full bg-accent px-5 py-2.5 text-sm font-semibold text-accent-foreground  transition-all hover:bg-accent-strong cursor-pointer"
                  >
                    <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 4v16m8-8H4" />
                    </svg>
                    {indexedCount ? "Choose sources" : "Add sources"}
                  </button>
                </>
              ) : (
                <>
                  <h4 className="font-display text-sm font-semibold text-foreground">Ask Docify about your documents</h4>
                  <p className="text-xs text-muted mt-1 mb-6 leading-relaxed">
                    Questions search only the sources you&apos;ve selected for this session.
                  </p>
                </>
              )}
            </div>
          ) : (
            <div className="flex flex-col gap-4 max-w-3xl mx-auto w-full">
              {messages.map((msg, i) => (
                <motion.div
                  key={i}
                  initial={reduceMotion ? false : { opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  transition={{ duration: 0.18 }}
                  className={`min-w-0 rounded-lg px-4 py-3 ${
                    msg.role === "user"
                      ? "ml-6 max-w-[85%] self-end bg-accent-soft text-foreground"
                      : "w-full self-start border border-border-subtle bg-surface text-foreground sm:px-5"
                  }`}
                >
                  {msg.role === "user" ? (
                    <p className="whitespace-pre-wrap wrap-anywhere text-sm leading-relaxed">{msg.content}</p>
                  ) : (
                    <div className="relative">
                      <MarkdownRenderer
                        content={msg.content}
                        isStreaming={isStreaming && i === messages.length - 1}
                        onCitationClick={handleCitationClick}
                      />
                      {userId && msg.content.trim() && !(i === messages.length - 1 && (isLoading || isStreaming)) && (
                        <button
                          type="button"
                          onMouseDown={(event) => event.preventDefault()}
                          onClick={(event) => {
                            const selection = window.getSelection();
                            const answer = event.currentTarget.parentElement;
                            const excerpt = selection?.anchorNode && selection.focusNode &&
                              answer?.contains(selection.anchorNode) && answer.contains(selection.focusNode)
                              ? selection.toString().trim() : "";
                            setBoard({ capture: {
                              text: (excerpt || msg.content).slice(0, 20000),
                              source: getActiveSessionTitle(),
                            } });
                          }}
                          className="mt-2 inline-flex min-h-9 items-center gap-1.5 rounded-md border border-border-subtle px-2.5 text-xs font-medium text-muted hover:bg-surface-2 hover:text-foreground"
                        ><NotebookPen size={14} /> Save to notes</button>
                      )}
                      {isLoading && i === messages.length - 1 && msg.content === "" && (
                        <div className="flex gap-1 items-center py-1 mt-2">
                          <div className="w-1.5 h-1.5 bg-accent rounded-full animate-bounce" style={{ animationDelay: '0ms' }} />
                          <div className="w-1.5 h-1.5 bg-accent rounded-full animate-bounce" style={{ animationDelay: '150ms' }} />
                          <div className="w-1.5 h-1.5 bg-accent rounded-full animate-bounce" style={{ animationDelay: '300ms' }} />
                        </div>
                      )}
                    </div>
                  )}
                </motion.div>
              ))}
              <div ref={messagesEndRef} />
            </div>
          )}
        </div>

        {/* Input Form */}
        <div className="shrink-0 border-t border-border-subtle bg-surface/70 p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:p-4">
          {(isLoading || isStreaming) && (
            <p role="status" className="mx-auto mb-2 max-w-3xl px-2 text-xs text-muted">
              {isLoading ? "Preparing your answer…" : "Receiving your answer…"}
            </p>
          )}
          {!busy && !isLoadingMessages && !question && suggestions.length > 0 && (
            <div id="document-questions" className="mx-auto mb-2 flex max-w-3xl flex-wrap gap-2">
              {suggestions.map((suggestion, index) => (
                <button key={suggestion} type="button" onClick={() => fillQuestion(suggestion)}
                  className="min-w-0 max-w-full rounded-lg border border-border-subtle px-2.5 py-1.5 text-left text-xs text-foreground hover:border-accent">
                  <span className="line-clamp-2 break-words">{suggestion}</span>
                  {index === 0 && <kbd className="hidden text-muted sm:inline">Tab to fill</kbd>}
                </button>
              ))}
            </div>
          )}
          <div className="mx-auto flex w-full max-w-3xl items-end gap-2 rounded-xl border border-border-subtle bg-surface p-2 shadow-[var(--shadow-soft)] focus-within:border-accent/60 focus-within:ring-1 focus-within:ring-accent/30">
            <textarea
              ref={composer}
              aria-label="Ask about your sources"
              rows={2}
              maxLength={8000}
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              onKeyDown={handleKeyDown}
              placeholder="Ask a question about your sources..."
              className="min-w-0 flex-1 resize-none bg-transparent px-2 py-1 text-base text-foreground placeholder-muted sm:text-sm outline-none"
            />
            <button
              onClick={() => sendMessage()}
              aria-label="Send message"
              disabled={busy || historyPending || isLoadingMessages || !question.trim()}
              className="px-5 py-3 bg-accent hover:bg-accent-strong disabled:bg-surface-2 text-accent-foreground disabled:text-muted rounded-xl font-medium  disabled:shadow-none disabled:opacity-60 disabled:cursor-not-allowed transition-all flex items-center justify-center cursor-pointer"
            >
              {isLoading || isStreaming ? (
                <div className="w-4 h-4 border-2 border-accent-foreground border-t-transparent rounded-full animate-spin" />
              ) : (
                <ArrowUp size={17} />
              )}
            </button>
          </div>
        </div>
      </div>

      {board && userId && <NotesBoard key={userId} account={userId} capture={board.capture} onClose={() => setBoard(null)} />}

      {/* ── Sources slide-over panel (declutters the rail) ───────── */}
      {isSourcesOpen && (
        <div
          className="fixed inset-0 z-50 bg-black/25"
          onClick={() => setIsSourcesOpen(false)}
        />
      )}
      <aside
        className={`
          fixed inset-y-0 right-0 z-50 flex h-full w-full sm:w-[min(30rem,100vw)] flex-col
          bg-surface border-l border-border-subtle shadow-2xl
          transition-transform duration-300 ease-in-out
          ${isSourcesOpen ? "translate-x-0" : "translate-x-full"}
        `}
        aria-hidden={!isSourcesOpen}
        inert={!isSourcesOpen}
      >
        <div className="flex items-center justify-between px-5 py-4 border-b border-border-subtle flex-shrink-0">
          <div className="flex items-center gap-2.5">
            <div className="w-8 h-8 rounded-lg bg-accent-soft flex items-center justify-center text-accent">
              <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M7 16a4 4 0 01-.88-7.903A5 5 0 1115.9 6L16 6a5 5 0 011 9.9M15 13l-3-3m0 0l-3 3m3-3v12" />
              </svg>
            </div>
            <div>
              <h3 className="text-sm font-semibold text-foreground leading-tight">Sources</h3>
              <p className="text-[10px] text-muted leading-tight">{selectedCount} of {indexedCount} selected for retrieval</p>
            </div>
          </div>
          <button
            onClick={() => setIsSourcesOpen(false)}
            className="flex h-8 w-8 items-center justify-center rounded-lg border border-border-subtle text-muted hover:text-foreground hover:bg-surface-2 transition-all cursor-pointer"
            aria-label="Close sources"
          >
            <svg className="w-4 h-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2.5} d="M6 18L18 6M6 6l12 12" />
            </svg>
          </button>
        </div>
        <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-3 pb-[max(0.75rem,env(safe-area-inset-bottom))] sm:p-5">
          <FileUpload
            mode="sidebar"
            uploadedFiles={uploadedFiles}
            setUploadedFiles={setUploadedFiles}
            selectedFiles={selectedFiles}
            setSelectedFiles={setSelectedFiles}
            onIndexed={handleIndexed}
            onFileClick={(filename) => {
              handleFileClick(filename);
              setIsSourcesOpen(false);
            }}
          />
        </div>
      </aside>

      {/* ── PDF Viewer Panel ──────────────────────────────────── */}
      {/* On desktop: right-side panel that expands inline.       */}
      {/* On mobile:  fixed overlay panel over the full screen.   */}
      <div
        className={`
          xl:relative xl:flex xl:h-full transition-all duration-300
          ${
            activeCitation
              ? "fixed inset-y-0 right-0 z-40 w-full xl:w-auto xl:static xl:z-auto"
              : "hidden xl:flex xl:w-0"
          }
        `}
      >
        <PdfViewerPanel
          key={JSON.stringify([activeCitation?.source, activeCitation?.page])}
          citation={activeCitation}
          onClose={() => setActiveCitation(null)}
        />
      </div>

    </div>
  );
}
