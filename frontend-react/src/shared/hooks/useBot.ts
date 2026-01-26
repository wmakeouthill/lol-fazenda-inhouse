import { api } from '@/shared/services/api';

export function useBot() {
    const sendMessage = async (channelId: string, message: string) => {
        return api.post('/bot/send', { channelId, message });
    };

    const sendEmbed = async (channelId: string, embed: any) => {
        return api.post('/bot/embed', { channelId, embed });
    };

    // More bot functionalities as needed from original BotService
    // Angular BotService seemed mostly about Discord integration which is handled by DiscordService/Store?
    // Checking dependency: Angular AudioService was simple.

    return {
        sendMessage,
        sendEmbed
    };
}
