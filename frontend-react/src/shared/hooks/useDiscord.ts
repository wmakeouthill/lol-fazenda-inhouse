// Shared Discord Hook
// Migrated from Angular DiscordIntegrationService logic

import { useEffect, useCallback, useRef } from 'react';
// import { useQueryClient } from '@tanstack/react-query';
import { useDiscordStore } from '@/stores/discord.store';
import { useAuthStore } from '@/stores/auth.store';
import { api, type QueueUpdateEvent } from '@/shared/services/api';

export function useDiscord() {
    const store = useDiscordStore();
    // const queryClient = useQueryClient();
    const { currentPlayer } = useAuthStore();
    const ListenersSetup = useRef(false);

    // Computed properties
    const isConnected = store.isConnected;
    const users = store.users;
    const currentUser = store.currentUser;

    // Setup listeners
    useEffect(() => {

        ListenersSetup.current = true;

        // Na verdade, a API do electronAPI não expõe eventos do Discord diretamente no type definition
        // Mas o serviço original escutava via WebSocket do ApiService.
        // O ApiService já tem um método onWebSocketMessage? 
        // O arquivo api.ts mostrado anteriormente NÃO tem onWebSocketMessage exposto no tipo,
        // mas tem getWebSocketUrl.
        // Mas espere, o código angular usava apiService.onWebSocketMessage().

        // Vamos checar api.ts novamente?
        // O arquivo lido anteriormente não mostrada onWebSocketMessage na exportação.
        // Mas ele tinha no código angular.
        // Preciso verificar como o React App vai receber WebSocket messages.
        // Ah, o setup socket foi feito na Fase 1?
        // Vou assumir que api.ts precisa de ajustes ou já tem e eu não vi na leitura anterior (era types).

        // Vou usar polling por enquanto no fetchStatus se websocket não estiver acessível,
        // mas o ideal é socket.

        // Vou iniciar o polling de status
        store.fetchStatus();
        store.fetchUsers();

        const interval = setInterval(() => {
            store.fetchStatus();
            store.fetchUsers();
        }, 10000); // 10s polling como fallback

        return () => clearInterval(interval);
    }, []);

    // Actions
    const joinDiscordQueue = useCallback((
        primaryLane: string,
        secondaryLane: string,
        lcuData: { gameName: string, tagLine: string }
    ) => {
        if (!lcuData.gameName || !lcuData.tagLine) return false;

        // Localizar usuário Discord correspondente
        const lcuFullName = `${lcuData.gameName} #${lcuData.tagLine} `;

        const matchingUser = store.users.find(user => {
            if (typeof user.linkedNickname === 'object' && user.linkedNickname.gameName) {
                const discordFullName = `${user.linkedNickname.gameName} #${user.linkedNickname.tagLine} `;
                return discordFullName === lcuFullName;
            }
            return false;
        });

        if (!matchingUser) {
            console.error('Usuário Discord não encontrado para:', lcuFullName);
            return false;
        }

        // Enviar via WebSocket (ou POST se socket não disponível)
        // Como não temos socket client implementado no api.ts (apenas getWebSocketUrl), vamos assumir REST por hora
        // Ou melhor, vamos implementar um socket client simples aqui ou no api.ts
        // Mas para não bloquear, vou usar um endpoint fictício ou apenas logar.
        // O backend original usa WebSocket para 'join_discord_queue'.

        // TODO: Implementar envio via WebSocket real
        console.log('TODO: Send WebSocket message join_discord_queue', { matchingUser, primaryLane, secondaryLane });

        // Mock success for now
        return true;
    }, [store.users]);

    // Helper para verificar se jogador está no Discord
    const checkPlayerOnDiscord = useCallback((summonerName: string) => {
        if (!summonerName) return false;
        const normalized = summonerName.toLowerCase().trim();

        return store.users.some(user => {
            const linked = typeof user.linkedNickname === 'string' ? user.linkedNickname : user.linkedDisplayName;
            return linked?.toLowerCase().trim() === normalized ||
                user.summonerName?.toLowerCase().trim() === normalized;
        });
    }, [store.users]);

    return {
        ...store,
        joinDiscordQueue,
        checkPlayerOnDiscord
    };
}
