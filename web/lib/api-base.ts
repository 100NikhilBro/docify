const configuredBase = process.env.NEXT_PUBLIC_BASE_API_URL?.trim()
  || process.env.NEXT_PUBLIC_API_URL?.trim();

export const API_BASE = (configuredBase || (
  process.env.NODE_ENV === "production"
    ? "https://pdf-rag-wjgd.onrender.com"
    : "http://localhost:8000"
)).replace(/\/+$/, "");
