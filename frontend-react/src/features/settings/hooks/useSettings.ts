import { useState, useEffect, useCallback } from 'react';
import { useAuthStore } from '@/stores/auth.store';
import { useDiscordStore } from '@/stores/discord.store';
import { api } from '@/shared/services/api';
import { useElectron } from '@/shared/hooks/useElectron';

interface SettingsForm {
    summonerName: string;
    region: string;
    riotApiKey: string;
    discordBotToken: string;
    discordChannel: string;
}

export function useSettings() {
    const { currentPlayer, isConnected, lcuStatus, setCurrentPlayer } = useAuthStore();
    const { isConnected: isDiscordConnected, fetchStatus: fetchDiscordStatus } = useDiscordStore();
    const { isElectron } = useElectron();

    const [isLoading, setIsLoading] = useState(false);
    const [specialUsers, setSpecialUsers] = useState<string[]>([]);

    // Form state
    const [form, setForm] = useState<SettingsForm>({
        summonerName: '',
        region: 'br1',
        riotApiKey: '',
        discordBotToken: '',
        discordChannel: ''
    });

    // Load special users and initial settings
    useEffect(() => {
        loadSettings();
    }, []);

    const loadSettings = async () => {
        try {
            // Load special users
            const response = await api.get('/settings');
            if (response.data?.special_users) {
                let users: string[] = [];
                if (typeof response.data.special_users === 'string') {
                    try {
                        const parsed = JSON.parse(response.data.special_users);
                        if (Array.isArray(parsed)) {
                            users = parsed.map((s: any) => String(s).toLowerCase().trim());
                        }
                    } catch (e) {
                        console.warn('Failed to parse special_users JSON string', e);
                    }
                } else if (Array.isArray(response.data.special_users)) {
                    users = response.data.special_users.map((s: any) => String(s).toLowerCase().trim());
                }
                setSpecialUsers(users);
            }

            // Sync form with current values if available
            // Note: Sensitive values like API Key might not be returned by backend for security,
            // but we can set defaults or leave empty.
        } catch (error) {
            console.error('Failed to load settings', error);
        }
    };

    const normalizePlayerIdentifier = (player: any): string => {
        if (!player) return '';

        // Priority 1: gameName#tagLine
        if (player.gameName && player.tagLine) {
            return `${player.gameName}#${player.tagLine}`.toLowerCase().trim();
        }

        // Priority 2: displayName (often contains #)
        if (player.displayName) {
            return player.displayName.toLowerCase().trim();
        }

        // Priority 3: summonerName (legacy)
        return (player.summonerName || '').toLowerCase().trim();
    };

    const isSpecialUser = useCallback((): boolean => {
        const id = normalizePlayerIdentifier(currentPlayer);
        const isSpecial = !!id && specialUsers.includes(id);

        if (import.meta.env.DEV) {
            // console.log('Checking special user:', { id, isSpecial, specialUsers });
        }

        return isSpecial;
    }, [currentPlayer, specialUsers]);

    // Actions
    const refreshLCUConnection = async () => {
        if (!isConnected) return;
        setIsLoading(true);
        try {
            // Force backend to refresh LCU data
            await api.post('/lcu/refresh');
            // Give it a moment, usually data comes back via WebSocket/Events
            // But we can also refetch current player
            setTimeout(async () => {
                const playerRes = await api.get('/auth/current-player');
                if (playerRes.data) {
                    setCurrentPlayer(playerRes.data);
                }
                setIsLoading(false);
            }, 1000);
        } catch (error) {
            console.error('Failed to refresh LCU', error);
            setIsLoading(false);
        }
    };

    const savePlayerSettings = async () => {
        if (!form.summonerName) return;
        setIsLoading(true);
        try {
            await api.post('/auth/manual-setup', {
                summonerName: form.summonerName,
                region: form.region
            });
            // Reload player data
            const playerRes = await api.get('/auth/current-player');
            if (playerRes.data) {
                setCurrentPlayer(playerRes.data);
            }
            alert('Configurações de jogador salvas com sucesso!');
        } catch (error) {
            console.error('Failed to save player settings', error);
            alert('Erro ao salvar configurações.');
        } finally {
            setIsLoading(false);
        }
    };

    const refreshPlayerData = async () => {
        setIsLoading(true);
        try {
            const playerRes = await api.get('/auth/current-player');
            if (playerRes.data) {
                setCurrentPlayer(playerRes.data);
                alert('Dados atualizados!');
            }
        } catch (error) {
            console.error('Failed to refresh player data', error);
        } finally {
            setIsLoading(false);
        }
    };

    const clearPlayerData = () => {
        if (confirm('Tem certeza que deseja limpar seus dados locais?')) {
            setCurrentPlayer(null);
            localStorage.removeItem('summonerName');
        }
    };

    const updateRiotApiKey = async () => {
        if (!form.riotApiKey) return;
        setIsLoading(true);
        try {
            await api.post('/settings/riot-api', { key: form.riotApiKey });
            alert('API Key atualizada com sucesso!');
            setForm(f => ({ ...f, riotApiKey: '' })); // Clear for security
        } catch (error) {
            console.error('Failed to update Riot API Key', error);
            alert('Erro ao atualizar API Key.');
        } finally {
            setIsLoading(false);
        }
    };

    const updateDiscordBotToken = async () => {
        if (!form.discordBotToken) return;
        setIsLoading(true);
        try {
            await api.post('/settings/discord-bot', { token: form.discordBotToken });
            alert('Token do Bot atualizado!');
            setForm(f => ({ ...f, discordBotToken: '' }));
            fetchDiscordStatus();
        } catch (error) {
            console.error('Failed', error);
            alert('Erro ao atualizar token.');
        } finally {
            setIsLoading(false);
        }
    };

    const updateDiscordChannel = async () => {
        if (!form.discordChannel) return;
        setIsLoading(true);
        try {
            await api.post('/settings/discord-channel', { channel: form.discordChannel });
            alert('Canal atualizado!');
        } catch (error) {
            console.error('Failed', error);
        } finally {
            setIsLoading(false);
        }
    };

    const testDraftTimerMessages = async () => {
        try {
            await api.post('/debug/test-draft-timer');
            console.log('Test timer message sent');
        } catch (error) {
            console.error('Failed to test timer', error);
        }
    };

    return {
        // State
        currentPlayer,
        isConnected,
        lcuStatus,
        isDiscordConnected,
        isLoading,
        form: {
            values: form,
            set: setForm,
            handleChange: (field: keyof SettingsForm, value: string) =>
                setForm(f => ({ ...f, [field]: value }))
        },

        // Computed
        isSpecialUser: isSpecialUser(),
        normalizePlayerIdentifier,

        // Actions
        refreshLCUConnection,
        savePlayerSettings,
        refreshPlayerData,
        clearPlayerData,
        updateRiotApiKey,
        updateDiscordBotToken,
        updateDiscordChannel,
        testDraftTimerMessages
    };
}
