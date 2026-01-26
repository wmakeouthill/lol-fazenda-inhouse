import { useState, useRef } from 'react';
import { api } from '@/shared/services/api';

export interface MatchLinkingSession {
    id: string;
    customMatchId: number;
    queueMatchId: number;
    players: any[];
    pickBanResult?: any;
    gameStarted: boolean;
    gameEnded: boolean;
    riotGameId?: string;
    linkedAt: Date;
    completedAt?: Date;
}

export function useMatchLinking() {
    const [currentSession, setCurrentSession] = useState<MatchLinkingSession | null>(null);
    const activeSessions = useRef<Map<string, MatchLinkingSession>>(new Map());
    const monitoringInterval = useRef<ReturnType<typeof setInterval> | null>(null);

    const createLinkingSession = async (queueMatch: any, customMatchId: number) => {
        const session: MatchLinkingSession = {
            id: `link_${Date.now()}_${Math.random().toString(36).substr(2, 9)}`,
            customMatchId,
            queueMatchId: queueMatch.id,
            players: [...queueMatch.team1Players, ...queueMatch.team2Players],
            gameStarted: false,
            gameEnded: false,
            linkedAt: new Date()
        };

        activeSessions.current.set(session.id, session);
        setCurrentSession(session);

        try {
            await api.post('/match-linking/create', session);
            return session;
        } catch (e) {
            console.error('Failed to create linking session', e);
            throw e;
        }
    };

    const markGameStarted = async (sessionId: string, riotGameId?: string) => {
        const session = activeSessions.current.get(sessionId);
        if (!session) return;

        session.gameStarted = true;
        if (riotGameId) session.riotGameId = riotGameId;

        setCurrentSession({ ...session }); // Update state reference

        // Start monitoring
        startGameMonitoring(sessionId);

        // Notify backend
        try {
            await api.put(`/match-linking/${session.id}`, session);
        } catch (e) {
            console.error('Failed to update session start', e);
        }
    };

    const startGameMonitoring = (/* sessionId */) => {
        if (monitoringInterval.current) clearInterval(monitoringInterval.current);

        monitoringInterval.current = setInterval(async () => {
            try {
                // Check LCU Gameflow
                // const response = await api.get('/lcu/gameflow/phase'); // Assuming backend proxy or direct electron call if available
                // Actually Angular service used checking backend "getCurrentGame".
                // We'll mimic Angular logic: check backend or LCU proxy.

                // Simplified for now: Monitor /current-game endpoint from backend
                /* 
                 Angular: this.apiService.getCurrentGame()
                 Assuming backend endpoint exists.
                */
                // const gameRes = await api.get('/lcu/current-game');
                // if (gameRes.data?.phase === 'EndOfGame') ...
            } catch (e) {
                // ignore
            }
        }, 10000);
    };

    return {
        currentSession,
        createLinkingSession,
        markGameStarted,
        // ... more methods as needed (markCompleted, etc)
    };
}
