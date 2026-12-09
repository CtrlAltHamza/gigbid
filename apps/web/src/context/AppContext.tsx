import React, { createContext, useContext, useState, useEffect } from 'react';
import { Job, Proposal, MessageThread, AgentRun, MemoryRule, UserSettings, AnalyticsSummary, PersonaType } from '../types';
import { api } from '../lib/api';

const EMPTY_ANALYTICS: AnalyticsSummary = {
  proposals_sent: 0,
  won_count: 0,
  replied_count: 0,
  interview_count: 0,
  hired_count: 0,
  reply_rate: 0,
  hire_rate: 0,
  connects_spent: 0,
  connects_roi: null,
  total_revenue_usd: null,
  avg_latency_seconds: null,
  avg_cost_per_bid_usd: null,
  outcomes_breakdown: {},
};

export type AppView = 
  | 'onboarding'
  | 'inbox'
  | 'job_detail'
  | 'proposal_studio'
  | 'pipeline'
  | 'messages'
  | 'runs'
  | 'analytics'
  | 'settings';

interface AppContextType {
  currentView: AppView;
  setCurrentView: (view: AppView) => void;
  selectedJobId: string | null;
  setSelectedJobId: (id: string | null) => void;
  selectedProposalId: string | null;
  setSelectedProposalId: (id: string | null) => void;
  selectedThreadId: string | null;
  setSelectedThreadId: (id: string | null) => void;
  selectedRunId: string | null;
  setSelectedRunId: (id: string | null) => void;
  
  // Data state
  jobs: Job[];
  proposals: Proposal[];
  messages: MessageThread[];
  runs: AgentRun[];
  rules: MemoryRule[];
  settings: UserSettings;
  analytics: AnalyticsSummary;
  
  // Actions
  selectJobForDetail: (jobId: string) => void;
  openProposalStudio: (proposalId: string) => void;
  generateProposalAction: (jobId: string, persona: PersonaType) => Promise<void>;
  submitProposalAction: (proposalId: string, editedContent?: string) => Promise<void>;
  rejectProposalAction: (proposalId: string, feedback: string) => Promise<void>;
  bookInterviewSlotAction: (threadId: string, slot: string) => Promise<void>;
  sendClientMessageAction: (threadId: string, text: string) => Promise<void>;
  deleteMemoryRuleAction: (ruleId: string) => Promise<void>;
  updateSettingsAction: (newSettings: Partial<UserSettings>) => Promise<void>;
  triggerScoutAction: () => Promise<void>;
  toggleDegradedMode: () => void;
  setPersona: (persona: PersonaType) => void;
  
  // Notifications
  notification: { type: 'success' | 'warning' | 'error' | 'info'; message: string } | null;
  setNotification: (notif: { type: 'success' | 'warning' | 'error' | 'info'; message: string } | null) => void;
}

const AppContext = createContext<AppContextType | undefined>(undefined);

export const AppProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [currentView, setCurrentView] = useState<AppView>('inbox');
  const [selectedJobId, setSelectedJobId] = useState<string | null>(null);
  const [selectedProposalId, setSelectedProposalId] = useState<string | null>(null);
  const [selectedThreadId, setSelectedThreadId] = useState<string | null>(null);
  const [selectedRunId, setSelectedRunId] = useState<string | null>(null);

  const [jobs, setJobs] = useState<Job[]>([]);
  const [proposals, setProposals] = useState<Proposal[]>([]);
  const [messages, setMessages] = useState<MessageThread[]>([]);
  const [runs, setRuns] = useState<AgentRun[]>([]);
  const [rules, setRules] = useState<MemoryRule[]>([]);
  const [analytics, setAnalytics] = useState<AnalyticsSummary>(EMPTY_ANALYTICS);
  const [settings, setSettings] = useState<UserSettings>({
    persona: 'ai_engineer',
    autonomy_level: 'draft_and_ask',
    hourly_rate_floor: 75,
    max_daily_connects: 40,
    connects_balance: 150,
    degraded_mode_simulated: false,
    min_client_rating: 4.5,
    auto_submit_confidence_threshold: 0.95,
  });

  const [notification, setNotification] = useState<{ type: 'success' | 'warning' | 'error' | 'info'; message: string } | null>(null);

  // Sync initial data from backend if available
  useEffect(() => {
    async function loadData() {
      const results = await Promise.allSettled([
          api.getJobs(),
          api.getProposals(),
          api.getMessages(),
          api.getRuns(),
          api.getMemoryRules(),
          api.getSettings(),
          api.getAnalytics(),
        ]);
      const failures: string[] = [];
      const [j, p, m, r, rl, s, a] = results;
      if (j.status === 'fulfilled') {
        const jobsResponse = j.value;
          // Normalize jobs to ensure all fields are safe
          const normalized = jobsResponse.map((item: any) => ({
            ...item,
            skills: item.skills || item.required_skills || [],
            red_flags: item.red_flags || item.warning_signals || [],
            deliverables: item.deliverables || [],
            requirement_matches: item.requirement_matches || [],
            fit_score: typeof item.fit_score === 'number' && item.fit_score <= 1 ? Math.round(item.fit_score * 100) : (item.fit_score ?? 0),
            risk_level: item.risk_level || (item.is_scam ? 'scam' : 'safe'),
            scam_score: item.scam_score ?? (item.risk_score || 0.1),
            client: typeof item.client === 'string' ? item.client : (item.client_id ? `Client ${item.client_id}` : "Unknown client"),
          }));
          setJobs(normalized);
      }
      else failures.push('jobs');
      if (p.status === 'fulfilled') setProposals(p.value);
      else failures.push('proposals');
      if (m.status === 'fulfilled') setMessages(m.value);
      else failures.push('messages');
      if (r.status === 'fulfilled') setRuns(r.value);
      else failures.push('runs');
      if (rl.status === 'fulfilled') setRules(rl.value);
      else failures.push('memory rules');
      if (s.status === 'fulfilled') setSettings(prev => ({ ...prev, ...s.value }));
      else failures.push('settings');
      if (a.status === 'fulfilled') setAnalytics({ ...EMPTY_ANALYTICS, ...a.value });
      else failures.push('analytics');
      if (failures.length) {
        setNotification({
          type: 'warning',
          message: `Live API data could not be loaded for: ${failures.join(', ')}.`,
        });
      }
    }
    loadData();
  }, []);

  const selectJobForDetail = (jobId: string) => {
    setSelectedJobId(jobId);
    setCurrentView('job_detail');
  };

  const openProposalStudio = (proposalId: string) => {
    setSelectedProposalId(proposalId);
    setCurrentView('proposal_studio');
  };

  const generateProposalAction = async (jobId: string, persona: PersonaType) => {
    try {
      const generated = await api.generateProposal(jobId, persona);
      setProposals(await api.getProposals());
      if (generated.status === 'drafted') {
        setSelectedProposalId(generated.id);
        setCurrentView('proposal_studio');
        setNotification({ type: 'success', message: 'Proposal draft generated and saved for your review.' });
      } else {
        setNotification({ type: 'warning', message: 'The agent did not recommend bidding on this job.' });
      }
    } catch (error) {
      setNotification({ type: 'error', message: `Proposal generation failed: ${String(error)}` });
    }
  };

  const submitProposalAction = async (proposalId: string, editedContent?: string) => {
    try {
      const current = proposals.find(proposal => proposal.id === proposalId);
      const edit = editedContent !== undefined && editedContent !== current?.draft_content
        ? editedContent
        : undefined;
      const result = await api.submitProposal(proposalId, edit);
      const [updatedProposals, updatedSettings, updatedAnalytics] = await Promise.all([
        api.getProposals(),
        api.getSettings(),
        api.getAnalytics(),
      ]);
      setProposals(updatedProposals);
      setSettings(prev => ({ ...prev, ...updatedSettings }));
      setAnalytics({ ...EMPTY_ANALYTICS, ...updatedAnalytics });
      setNotification({
        type: result.status === 'awaiting_approval' ? 'warning' : 'success',
        message: result.status === 'awaiting_approval'
          ? 'The edited draft needs a new review before submission.'
          : 'Proposal submission completed by the marketplace simulator.',
      });
    } catch (error) {
      setNotification({ type: 'error', message: `Proposal submission failed: ${String(error)}` });
    }
  };

  const rejectProposalAction = async (proposalId: string, feedback: string) => {
    try {
      await api.rejectProposal(proposalId, feedback);
      const [updatedProposals, updatedRules] = await Promise.all([
        api.getProposals(),
        api.getMemoryRules(),
      ]);
      setProposals(updatedProposals);
      setRules(updatedRules);
      setNotification({ type: 'info', message: 'Proposal rejected. Feedback was saved if it matched a promotion rule.' });
    } catch (error) {
      setNotification({ type: 'error', message: `Proposal rejection failed: ${String(error)}` });
    }
  };

  const bookInterviewSlotAction = async (threadId: string, slot: string) => {
    try {
      const hold = await api.bookInterviewSlot(threadId, slot);
      setMessages(previous => previous.map(thread =>
        thread.id === threadId ? { ...thread, booked_slot: slot } : thread
      ));
      setNotification({ type: 'success', message: `Calendar hold ${hold.hold_id} created for ${slot}.` });
    } catch (error) {
      setNotification({ type: 'error', message: `Calendar hold failed: ${String(error)}` });
    }
  };

  const sendClientMessageAction = async (threadId: string, text: string) => {
    try {
      await api.sendMessage(threadId, text);
      setMessages(await api.getMessages());
      setNotification({ type: 'success', message: 'Message recorded by the marketplace simulator.' });
    } catch (error) {
      setNotification({ type: 'error', message: `Message sending failed: ${String(error)}` });
    }
  };

  const deleteMemoryRuleAction = async (ruleId: string) => {
    try {
      await api.deleteMemoryRule(ruleId);
      setRules(await api.getMemoryRules());
      setNotification({ type: 'info', message: 'Memory rule deleted.' });
    } catch (error) {
      setNotification({ type: 'error', message: `Memory rule deletion failed: ${String(error)}` });
    }
  };

  const updateSettingsAction = async (newSettings: Partial<UserSettings>) => {
    try {
      const updatedSettings = await api.updateSettings(newSettings);
      setSettings(prev => ({ ...prev, ...updatedSettings }));
      setNotification({ type: 'success', message: 'Settings saved successfully.' });
    } catch (error) {
      setNotification({ type: 'error', message: `Settings update failed: ${String(error)}` });
    }
  };

  const triggerScoutAction = async () => {
    setNotification({ type: 'info', message: 'Scout agent scanning the GigSim marketplace...' });
    try {
      const result = await api.triggerScout();
      setJobs(await api.getJobs());
      setNotification({ type: 'success', message: `Scout completed: ${result.scanned_jobs} simulator jobs scanned.` });
    } catch (error) {
      setNotification({ type: 'error', message: `Scout failed: ${String(error)}` });
    }
  };

  const toggleDegradedMode = () => {
    const newState = !settings.degraded_mode_simulated;
    setSettings(prev => ({ ...prev, degraded_mode_simulated: newState }));
    if (newState) {
      setNotification({
        type: 'warning',
        message: 'Local degraded-mode display flag changed; no marketplace connection was switched.',
      });
    } else {
      setNotification({
        type: 'success',
        message: 'Local degraded-mode display flag cleared; this does not change marketplace connectivity.',
      });
    }
  };

  const setPersona = (persona: PersonaType) => {
    setSettings(prev => ({ ...prev, persona }));
    setNotification({ type: 'info', message: `Active persona switched to: ${persona.replace('_', ' ').toUpperCase()}` });
  };

  return (
    <AppContext.Provider
      value={{
        currentView,
        setCurrentView,
        selectedJobId,
        setSelectedJobId,
        selectedProposalId,
        setSelectedProposalId,
        selectedThreadId,
        setSelectedThreadId,
        selectedRunId,
        setSelectedRunId,
        jobs,
        proposals,
        messages,
        runs,
        rules,
        settings,
        analytics,
        selectJobForDetail,
        openProposalStudio,
        generateProposalAction,
        submitProposalAction,
        rejectProposalAction,
        bookInterviewSlotAction,
        sendClientMessageAction,
        deleteMemoryRuleAction,
        updateSettingsAction,
        triggerScoutAction,
        toggleDegradedMode,
        setPersona,
        notification,
        setNotification,
      }}
    >
      {children}
    </AppContext.Provider>
  );
};

export const useApp = () => {
  const context = useContext(AppContext);
  if (!context) {
    throw new Error('useApp must be used within an AppProvider');
  }
  return context;
};

