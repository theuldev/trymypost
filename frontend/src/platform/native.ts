import type { RagDocumentCreated } from "@/types";

export async function copyText(text: string): Promise<void> {
  await navigator.clipboard.writeText(text);
}

export async function copyPageLink(): Promise<void> {
  await copyText(window.location.href);
}

export async function copyPng(blob: Blob): Promise<void> {
  if (!navigator.clipboard?.write || typeof ClipboardItem === "undefined") {
    throw new Error("Image clipboard is unavailable in this browser");
  }
  await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
}

export async function saveBlob(blob: Blob, fileName: string): Promise<boolean> {
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = fileName;
  anchor.click();
  window.setTimeout(() => URL.revokeObjectURL(url), 0);
  return true;
}

/** Browser file picker replacement for the desktop-only native import dialog. */
export async function importRagDocumentFile(
  _title: string,
): Promise<RagDocumentCreated | null> {
  throw new Error("Use the browser file upload flow for RAG documents");
}

export async function requestNotificationPermission(): Promise<boolean> {
  if (!("Notification" in window)) return false;
  if (Notification.permission === "granted") return true;
  if (Notification.permission !== "default") return false;
  return (await Notification.requestPermission()) === "granted";
}

export async function notify(title: string, body: string): Promise<boolean> {
  if (!(await requestNotificationPermission())) return false;
  new Notification(title, { body });
  return true;
}
