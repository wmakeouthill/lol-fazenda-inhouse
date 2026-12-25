import { WinnerConfirmationModalComponent } from './winner-confirmation-modal.component';

// Forma do LoL real (25/12): summonerName vazio nos 10; nome e tag vêm preenchidos.
describe('escolha do vencedor: nomes como o LoL real devolve (E415)', () => {
  const modal = WinnerConfirmationModalComponent.prototype as any;
  const nomes = Array.from({ length: 10 }, (_, i) => `Jog ${i}#BR1`);
  const partida = {
    participants: nomes.map((_, i) => ({ participantId: i + 1, teamId: i < 5 ? 100 : 200, stats: {} })),
    participantIdentities: nomes.map((nome, i) => ({
      participantId: i + 1,
      player: { summonerName: '', gameName: nome.split('#')[0], tagLine: 'BR1', puuid: `p${i}` },
    })),
  };

  it('os 10 aparecem pelo nome#tag e quem está logado é reconhecido', () => {
    const jogadores = modal.normalizeMatchData(partida).participants;

    expect(jogadores.map((p: any) => p.summonerName)).toEqual(nomes);
    const eu = { summonerName: '', displayName: '', gameName: 'Jog 3', tagLine: 'BR1' };
    expect(jogadores.filter((p: any) => modal.isPlayerCurrentUser(p, eu)).map((p: any) => p.puuid)).toEqual(['p3']);
  });
});
