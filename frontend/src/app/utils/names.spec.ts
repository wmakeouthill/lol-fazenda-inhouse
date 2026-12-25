import { DraftConfirmationModalComponent } from '../components/draft/draft-confirmation-modal';
import { GameInProgressComponent } from '../components/game-in-progress/game-in-progress';
import { MatchFoundComponent } from '../components/match-found/match-found';

// E82: em toda tela do fluxo, "Ana#BR1" e "Ana#EUW" são duas pessoas
describe('Nomes nas telas', () => {
  const eu = { gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
  const outra = { summonerName: 'Ana#EUW' };
  const euNaSala = { summonerName: 'ana#br1' };

  for (const [tela, classe] of [
    ['aceite', MatchFoundComponent],
    ['jogo', GameInProgressComponent],
    ['confirmação', DraftConfirmationModalComponent],
  ] as const) {
    it(`${tela}: quem é o usuário`, () => {
      const quem = (player: any) => (classe.prototype as any).isPlayerCurrentUser.call({}, player, eu);
      expect(quem(outra)).toBeFalse();
      expect(quem(euNaSala)).toBeTrue();
    });
  }

  it('confirmação: a marca e o campeão não passam para o xará', () => {
    const modal = DraftConfirmationModalComponent.prototype as any;
    const falso = {
      confirmationData: () => ({ confirmations: ['Ana#BR1'] }),
      getPlayerIdentifier: (p: any) => p.summonerName,
    };
    expect(modal.isPlayerConfirmed.call(falso, outra)).toBeFalse();
    expect(modal.isPlayerConfirmed.call(falso, euNaSala)).toBeTrue();
    expect(modal.comparePlayers.call({}, eu, outra)).toBeFalse();
    expect(modal.comparePlayerWithId.call({}, outra, 'Ana#BR1')).toBeFalse();
  });
});
