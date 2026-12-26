import { apiRequest } from "./client";
import type {
  ChatRequest,
  ChatResponse,
  ConversationDetailResponse,
  ConversationListResponse,
} from "./types";

export function sendChat(
  token: string,
  payload: ChatRequest,
  signal?: AbortSignal,
): Promise<ChatResponse> {
  return apiRequest<ChatResponse>("/api/chat", {
    method: "POST",
    token,
    body: payload,
    signal,
  });
}

export function listConversations(
  token: string,
  params: { limit?: number; offset?: number } = {},
  signal?: AbortSignal,
): Promise<ConversationListResponse> {
  return apiRequest<ConversationListResponse>("/api/conversations", {
    token,
    query: { ...params },
    signal,
  });
}

export function getConversation(
  token: string,
  conversationId: string,
  signal?: AbortSignal,
): Promise<ConversationDetailResponse> {
  return apiRequest<ConversationDetailResponse>(
    `/api/conversations/${encodeURIComponent(conversationId)}`,
    { token, signal },
  );
}
