// API Service - HTTP Client Base
// Migrated from Angular frontend/src/app/services/api.ts

import axios, { type AxiosInstance, type AxiosError } from 'axios';

// Declaração global para Electron API
declare global {
    interface Window {
        electronAPI?: ElectronAPI;
    }
}

export interface ElectronAPI {
    // LCU Events
    onLCUStatus: (callback: (data: LCUStatusEvent) => void) => void;
    onLCUConnected: (callback: (data: LCUSummonerEvent) => void) => void;
    onLCUDisconnected: (callback: () => void) => void;

    // Match Events
    onMatchFound: (callback: (data: MatchFoundEvent) => void) => void;
    onMatchAccepted: (callback: (data: MatchAcceptedEvent) => void) => void;
    onMatchDeclined: (callback: (data: MatchDeclinedEvent) => void) => void;
    onMatchCancelled: (callback: () => void) => void;

    // Draft Events
    onDraftStarted: (callback: (data: DraftStartedEvent) => void) => void;
    onDraftUpdate: (callback: (data: DraftUpdateEvent) => void) => void;
    onDraftTimer: (callback: (data: DraftTimerEvent) => void) => void;
    onDraftConfirmed: (callback: (data: DraftConfirmedEvent) => void) => void;

    // Game Events
    onGameStarted: (callback: (data: GameStartedEvent) => void) => void;
    onGameEnded: (callback: (data: GameEndedEvent) => void) => void;

    // Queue Events
    onQueueUpdate: (callback: (data: QueueUpdateEvent) => void) => void;
    onQueueJoined: (callback: () => void) => void;
    onQueueLeft: (callback: () => void) => void;

    // Acceptance Events
    onAcceptanceTimer: (callback: (data: AcceptanceTimerEvent) => void) => void;
    onAcceptanceProgress: (callback: (data: AcceptanceProgressEvent) => void) => void;

    // Winner Vote Events
    onWinnerVoteStarted: (callback: (data: WinnerVoteEvent) => void) => void;
    onWinnerVoteProgress: (callback: (data: WinnerVoteProgressEvent) => void) => void;

    // Game Actions
    gameActionAcceptMatch: (matchData: unknown) => Promise<boolean>;
    gameActionDeclineMatch: (matchData: unknown) => Promise<boolean>;
    gameActionJoinQueue: (queueData: unknown) => Promise<boolean>;
    gameActionLeaveQueue: (queueData: unknown) => Promise<boolean>;
    gameActionPickChampion: (pickData: unknown) => Promise<boolean>;
    gameActionBanChampion: (banData: unknown) => Promise<boolean>;
    gameActionConfirmDraft: (draftData: unknown) => Promise<boolean>;
    gameActionVoteWinner: (voteData: unknown) => Promise<boolean>;

    // Actions
    acceptMatch: (matchId: number) => Promise<void>;
    declineMatch: (matchId: number) => Promise<void>;
    pickChampion: (matchId: number, championId: number) => Promise<void>;
    banChampion: (matchId: number, championId: number) => Promise<void>;
    voteWinner: (matchId: number, teamId: number) => Promise<void>;

    // Backend Communication
    getBackendUrl: () => Promise<string>;
    sendToBackend: (event: string, data: unknown) => Promise<unknown>;

    // Platform
    getPlatform: () => string;
    isWindows: () => boolean;
    isMac: () => boolean;
    isLinux: () => boolean;
}

// Event Types
interface LCUStatusEvent {
    isConnected: boolean;
    summoner?: LCUSummonerEvent;
    gameflowPhase?: string;
}

interface LCUSummonerEvent {
    displayName: string;
    gameName: string;
    tagLine: string;
    puuid: string;
    summonerId: number;
    profileIconId: number;
    summonerLevel: number;
}

interface MatchFoundEvent {
    matchId: number;
    teams: unknown;
    timeoutSeconds: number;
}

interface MatchAcceptedEvent {
    matchId: number;
    playerId: number;
}

interface MatchDeclinedEvent {
    matchId: number;
    playerId: number;
}

interface DraftStartedEvent {
    matchId: number;
    teams: unknown;
}

interface DraftUpdateEvent {
    matchId: number;
    phase: 'ban' | 'pick';
    currentTeam: 'blue' | 'red';
    currentPlayerIndex: number;
    bans: unknown;
    picks: unknown;
}

interface DraftTimerEvent {
    matchId: number;
    timeRemaining: number;
}

interface DraftConfirmedEvent {
    matchId: number;
    teams: unknown;
}

interface GameStartedEvent {
    matchId: number;
    teams: unknown;
}

interface GameEndedEvent {
    matchId: number;
    winnerTeam: number;
}

interface QueueUpdateEvent {
    playersInQueue: number;
    playersInQueueList: unknown[];
    isActive: boolean;
}

interface AcceptanceTimerEvent {
    matchId: number;
    timeRemaining: number;
}

interface AcceptanceProgressEvent {
    matchId: number;
    acceptedCount: number;
    totalPlayers: number;
}

interface WinnerVoteEvent {
    matchId: number;
}

interface WinnerVoteProgressEvent {
    matchId: number;
    votes: Record<string, number>;
}

/**
 * Verifica se está rodando no Electron
 */
export function isElectron(): boolean {
    return globalThis.window !== undefined && !!globalThis.window.electronAPI;
}

/**
 * Verifica se está no Windows
 */
export function isWindows(): boolean {
    if (isElectron() && globalThis.window.electronAPI?.isWindows) {
        return globalThis.window.electronAPI.isWindows();
    }
    if (globalThis.navigator === undefined) return false;
    // userAgent para detecção (navigator.platform está deprecado)
    return globalThis.navigator.userAgent.includes('Win');
}

/**
 * Obtém a URL base do backend
 */
function getBaseUrl(): string {
    // Electron mode - usar localhost
    if (isElectron()) {
        return 'http://localhost:5000';
    }

    // Browser mode - usar proxy do Vite (configurado no vite.config.ts para backend-python)
    // Se VITE_API_URL estiver definido, usa ele. Caso contrário usa /api para bater no proxy.
    return import.meta.env.VITE_API_URL || '/api';
}

/**
 * Obtém URL do WebSocket
 */
export function getWebSocketUrl(): string {
    const baseUrl = getBaseUrl();
    const wsUrl = baseUrl.replace('http://', 'ws://').replace('https://', 'wss://');
    return wsUrl;
}

/**
 * Cliente Axios configurado
 */
export const api: AxiosInstance = axios.create({
    baseURL: getBaseUrl(),
    headers: {
        'Content-Type': 'application/json',
    },
    timeout: 30000,
});

// Cache para supressão de erros repetidos
const errorSuppressionCache = new Map<string, number>();
const ERROR_SUPPRESSION_DURATION = 30000; // 30 segundos

/**
 * Interceptor de request - adiciona headers de autenticação
 */
api.interceptors.request.use(
    (config) => {
        // Adiciona header do summoner se disponível
        const summonerName = localStorage.getItem('summonerName');
        if (summonerName) {
            config.headers['X-Summoner-Name'] = summonerName;
        }

        // Adiciona timestamp para evitar cache
        if (config.method === 'get') {
            config.params = {
                ...config.params,
                _t: Date.now(),
            };
        }

        return config;
    },
    (error) => Promise.reject(error)
);

/**
 * Interceptor de response - tratamento de erros
 */
api.interceptors.response.use(
    (response) => response,
    (error: AxiosError) => {
        const errorKey = `${error.config?.method}-${error.config?.url}`;
        const currentTime = Date.now();
        const lastErrorTime = errorSuppressionCache.get(errorKey);

        // Suprimir erros repetidos
        if (lastErrorTime && currentTime - lastErrorTime < ERROR_SUPPRESSION_DURATION) {
            return Promise.reject(error);
        }

        errorSuppressionCache.set(errorKey, currentTime);

        // Log do erro
        console.error('[API Error]', {
            url: error.config?.url,
            method: error.config?.method,
            status: error.response?.status,
            message: error.message,
        });

        return Promise.reject(error);
    }
);

/**
 * Normaliza URL para evitar dupla barra
 */
export function normalizeUrl(baseUrl: string, path: string): string {
    const cleanBase = baseUrl.replace(/\/+$/, '');
    const cleanPath = path.replace(/^\/+/, '');
    return `${cleanBase}/${cleanPath}`;
}

// Exportar tipos para uso externo
export type {
    LCUStatusEvent,
    LCUSummonerEvent,
    MatchFoundEvent,
    DraftUpdateEvent,
    GameStartedEvent,
    QueueUpdateEvent,
};
