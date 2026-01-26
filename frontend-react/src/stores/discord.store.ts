// Discord Store
// Migrated from Angular DiscordIntegrationService

import { create } from 'zustand';
import { api } from '@/shared/services/api';

export interface DiscordUser {
    id: string;
    username: string;
    displayName: string;
    discriminator?: string;
    avatar?: string;
    hasAppOpen: boolean;

    // Dados de vinculação
    linkedNickname?: string | { gameName: string; tagLine: string };
    linkedDisplayName?: string;
    summonerName?: string; // Legacy

    // Status na fila
    isInQueue?: boolean;
}

interface DiscordState {
    // State
    isConnected: boolean;
    isInChannel: boolean;
    users: DiscordUser[];
    currentUser: DiscordUser | null;
    isDataStale: boolean;
    lastUpdate: number;

    // Actions
    setConnected: (connected: boolean) => void;
    setInChannel: (inChannel: boolean) => void;
    setUsers: (users: DiscordUser[]) => void;
    setCurrentUser: (user: DiscordUser | null) => void;
    setStale: (stale: boolean) => void;

    // Helper to fetch data
    fetchStatus: () => Promise<void>;
    fetchUsers: () => Promise<void>;
}

export const useDiscordStore = create<DiscordState>((set, get) => ({
    isConnected: false,
    isInChannel: false,
    users: [],
    currentUser: null,
    isDataStale: false,
    lastUpdate: 0,

    setConnected: (connected) => set({ isConnected: connected }),
    setInChannel: (inChannel) => set({ isInChannel: inChannel }),
    setUsers: (users) => set({
        users,
        lastUpdate: Date.now(),
        isDataStale: false
    }),
    setCurrentUser: (currentUser) => set({ currentUser }),
    setStale: (isDataStale) => set({ isDataStale }),

    fetchStatus: async () => {
        try {
            const response = await api.get('/discord/status');
            const { isConnected, inChannel } = response.data;
            set({
                isConnected: !!isConnected,
                isInChannel: !!inChannel
            });
        } catch (error) {
            console.error('[DiscordStore] Failed to fetch status', error);
            set({ isConnected: false });
        }
    },

    fetchUsers: async () => {
        try {
            const response = await api.get('/discord/users');
            const users = response.data.users || response.data.data || [];
            set({
                users,
                lastUpdate: Date.now(),
                isDataStale: false
            });
        } catch (error) {
            console.error('[DiscordStore] Failed to fetch users', error);
            // Don't clear users on error to allow stale data display
            set({ isDataStale: true });
        }
    }
}));
