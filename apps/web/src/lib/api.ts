import {
  AgentRun,
  AnalyticsSummary,
  CalendarProviderStatus,
  Job,
  JobDetail,
  MemoryRule,
  MessageThread,
  Proposal,
  UserSettings,
} from '../types';

const API_HOST = (import.meta.env.VITE_API_URL || '').replace(/\/$/, '');
const BASE_URL = API_HOST ? `${API_HOST}/api` : '/api';

class ApiService {
  private token: string | null = null;

  setToken(token: string | null) {
    this.token = token;
    if (token) {
      localStorage.setItem('gigbid_token', token);
    } else {
      localStorage.removeItem('gigbid_token');
    }
  }

  getToken(): string | null {
    if (!this.token) {
      this.token = localStorage.getItem('gigbid_token');
    }
    return this.token;
  }

  private async request<T>(endpoint: string, options: RequestInit = {}): Promise<T> {
    const headers: Record<string, string> = {
      'Content-Type': 'application/json',
      ...(options.headers as Record<string, string>),
    };
    const token = this.getToken();
    if (token) headers.Authorization = `Bearer ${token}`;

    const response = await fetch(`${BASE_URL}${endpoint}`, { ...options, headers });
    if (!response.ok) {
      const detail = await response.text();
      throw new Error(`API ${response.status} for ${endpoint}: ${detail || response.statusText}`);
    }
    if (response.status === 204) return undefined as T;
    return response.json() as Promise<T>;
  }

  async getJobs(): Promise<Job[]> {
    return this.request<Job[]>('/jobs');
  }

  async getJob(id: string): Promise<Job> {
    return this.request<Job>(`/jobs/${encodeURIComponent(id)}`);
  }

  async getJobDetail(id: string, persona: string): Promise<JobDetail> {
    const query = new URLSearchParams({ persona_id: persona });
    return this.request<JobDetail>(`/jobs/${encodeURIComponent(id)}?${query.toString()}`);
  }

  async triggerScout(): Promise<{ status: string; new_jobs: number; scanned_jobs: number }> {
    return this.request('/jobs/scout', { method: 'POST' });
  }

  async getProposals(): Promise<Proposal[]> {
    return this.request<Proposal[]>('/proposals');
  }

  async getProposal(id: string): Promise<Proposal> {
    return this.request<Proposal>(`/proposals/${encodeURIComponent(id)}`);
  }

  async generateProposal(jobId: string, persona: string): Promise<Proposal> {
    return this.request<Proposal>('/proposals/generate', {
      method: 'POST',
      body: JSON.stringify({ job_id: jobId, persona_id: persona }),
    });
  }

  async submitProposal(
    proposalId: string,
    editedContent?: string,
  ): Promise<{ status: string; approval_status?: string; submission_result?: Record<string, unknown> }> {
    return this.request(`/approvals/${encodeURIComponent(proposalId)}/resume`, {
      method: 'POST',
      body: JSON.stringify({
        thread_id: proposalId,
        action: editedContent === undefined ? 'approve' : 'edit',
        user_edits: editedContent,
      }),
    });
  }

  async rejectProposal(
    proposalId: string,
    feedback: string,
  ): Promise<{ status: string; approval_status?: string }> {
    return this.request(`/approvals/${encodeURIComponent(proposalId)}/resume`, {
      method: 'POST',
      body: JSON.stringify({
        thread_id: proposalId,
        action: 'reject',
        rejection_reason: feedback,
      }),
    });
  }

  async getPendingApprovals(): Promise<Proposal[]> {
    return this.request<Proposal[]>('/approvals/pending');
  }

  async getMessages(): Promise<MessageThread[]> {
    return this.request<MessageThread[]>('/messages');
  }

  async getCalendarStatus(): Promise<CalendarProviderStatus> {
    return this.request<CalendarProviderStatus>('/messages/calendar-status');
  }

  async sendMessage(threadId: string, text: string): Promise<{ status: string }> {
    return this.request(`/messages/${encodeURIComponent(threadId)}/reply`, {
      method: 'POST',
      body: JSON.stringify({
        thread_id: threadId,
        action: 'approve',
        edited_reply: text,
        idempotency_key: crypto.randomUUID(),
      }),
    });
  }

  async bookInterviewSlot(threadId: string, slot: string): Promise<{ success: boolean; hold_id: string }> {
    return this.request(`/messages/${encodeURIComponent(threadId)}/book-slot`, {
      method: 'POST',
      body: JSON.stringify({ slot, action: 'approve' }),
    });
  }

  async getRuns(): Promise<AgentRun[]> {
    return this.request<AgentRun[]>('/runs');
  }

  async getRun(runId: string): Promise<AgentRun> {
    return this.request<AgentRun>(`/runs/${encodeURIComponent(runId)}`);
  }

  async getAnalytics(): Promise<AnalyticsSummary> {
    return this.request<AnalyticsSummary>('/analytics');
  }

  async getSettings(): Promise<UserSettings> {
    return this.request<UserSettings>('/settings');
  }

  async updateSettings(settings: Partial<UserSettings>): Promise<UserSettings> {
    return this.request<UserSettings>('/settings', {
      method: 'PATCH',
      body: JSON.stringify(settings),
    });
  }

  async getMemoryRules(): Promise<MemoryRule[]> {
    return this.request<MemoryRule[]>('/settings/memory-rules');
  }

  async deleteMemoryRule(id: string): Promise<{ success: boolean }> {
    return this.request(`/settings/memory-rules/${encodeURIComponent(id)}`, {
      method: 'DELETE',
    });
  }
}

export const api = new ApiService();
