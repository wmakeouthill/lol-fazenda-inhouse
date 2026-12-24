import { BotService } from '../../services/bot.service';
import { DraftConfirmationModalComponent } from './draft-confirmation-modal';

describe('Confirmação: quem é bot', () => {
  const isBot = (summonerName: string) =>
    DraftConfirmationModalComponent.prototype.isPlayerBot.call({ botService: new BotService() } as any, { summonerName });

  it('E05/RF12: nome de gente com "ai" ou "bot" não vira robô', () => {
    expect(['Mairon#BR1', 'Caio#BR1', 'Botelho#BR1', 'aimbot'].filter(isBot)).toEqual([]);
    expect(['Bot1', 'bot12'].filter(isBot)).toEqual(['Bot1', 'bot12']);
  });
});
