import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { discardPeriodicTasks, fakeAsync, TestBed, tick } from '@angular/core/testing';
import { of } from 'rxjs';
import { DraftanyModalComponent } from './components/draft/draft-champion-modal';
import { DraftConfirmationModalComponent } from './components/draft/draft-confirmation-modal';
import { LeaderboardComponent } from './components/leaderboard/leaderboard';
import { MatchFoundComponent } from './components/match-found/match-found';
import { MatchHistoryComponent } from './components/match-history/match-history';
import { WinnerConfirmationModalComponent } from './components/winner-confirmation-modal/winner-confirmation-modal.component';
import { ApiService } from './services/api';
import { ChampionService } from './services/champion.service';

/** E487: com 1, o texto da tela fica no singular. */
describe('singular nos textos com 1', () => {
  const ana = { gameName: 'Ana', tagLine: 'BR1', summonerName: 'Ana#BR1', displayName: 'Ana#BR1' };
  const assenta = () => new Promise((resolver) => setTimeout(resolver));
  const caixa = () => [...document.querySelectorAll('.confirm-dialog')].pop()?.textContent?.replace(/\s+/g, ' ') ?? '';

  function criar<T>(tipo: new (...args: any[]) => T, inputs: Record<string, unknown> = {}) {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    const fixture = TestBed.createComponent(tipo);
    for (const [nome, valor] of Object.entries(inputs)) fixture.componentRef.setInput(nome, valor);
    const tela = fixture.componentInstance as any;
    const texto = (seletor?: string) => {
      fixture.detectChanges();
      const raiz = fixture.nativeElement as HTMLElement;
      return (seletor ? raiz.querySelector(seletor)! : raiz).textContent!.replace(/\s+/g, ' ').trim();
    };
    return { fixture, tela, texto, http: TestBed.inject(HttpTestingController) };
  }

  afterEach(() =>
    document.querySelectorAll('app-confirm-dialog').forEach((aberto) => aberto.parentElement?.remove()));

  it('janela de escolha: "1 voto" no cartão e na resposta, "1 minuto atrás" na hora', async () => {
    const { fixture, tela, texto, http } = criar(WinnerConfirmationModalComponent,
      { matchId: 7, totalVotes: 1, currentPlayer: ana });
    fixture.detectChanges();
    tela.matchOptions.set([{ match: { gameId: 99 }, winningTeam: 'blue', ourPlayers: { blue: [], red: [] } }]);
    tela.voteCounts.set(new Map([[99, 1]]));
    tela.updateVoteCountsInOptions();
    expect(texto('.vote-badge')).toBe('🗳️ 1 de 1 voto');
    expect(tela.formatDate(Date.now() - 90_000)).toBe('1 minuto atrás');

    tela.selectedMatchIndex.set(0);
    void tela.confirmSelection();
    await assenta();
    http.expectOne((r) => r.url.endsWith('/status')).flush(false);
    await assenta();
    http.expectOne((r) => r.method === 'POST')
      .flush({ success: true, lcuGameId: 99, voteCount: 3, requiredVotes: 4 });
    await assenta();
    expect(caixa()).toContain('Aguardando mais 1 voto para finalizar');
  });

  it('janela de escolha: acima do necessário não escreve "8 de 6", e a barra para em 100% (E504)', () => {
    const { fixture, tela, texto } = criar(WinnerConfirmationModalComponent,
      { matchId: 7, totalVotes: 6, currentPlayer: ana });
    fixture.detectChanges();
    tela.matchOptions.set([{ match: { gameId: 99 }, winningTeam: 'blue', ourPlayers: { blue: [], red: [] } }]);
    const com = (votos: number) => {
      tela.voteCounts.set(new Map([[99, votos]]));
      tela.updateVoteCountsInOptions();
      const escrito = texto('.vote-badge');
      return [escrito, (fixture.nativeElement as HTMLElement).querySelector<HTMLElement>('.vote-progress-bar')!.style.width];
    };

    expect(com(8)).toEqual(['🗳️ 8 votos (mínimo 6)', '100%']);
    expect(com(6)).toEqual(['🗳️ 6 de 6 votos', '100%']);
    expect(com(3)).toEqual(['🗳️ 3 de 6 votos', '50%']);
    tela.requiredVotes.set(1);
    expect(com(2)).toEqual(['🗳️ 2 votos (mínimo 1)', '100%']);
    fixture.destroy();
  });

  it('ranking: "1 partida" e "1 jogo"', async () => {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    spyOn(TestBed.inject(ChampionService), 'preloadChampions').and.returnValue(of(true));
    const fixture = TestBed.createComponent(LeaderboardComponent);
    fixture.detectChanges();
    TestBed.inject(HttpTestingController).match((r) => r.url.includes('participants-leaderboard'))[0].flush({
      success: true,
      data: [{ summonerName: 'Ana#BR1', customGamesPlayed: 1, customWins: 1, favoriteChampion: 'Lux', favoriteChampionGames: 1 }],
    });
    await fixture.whenStable();
    await assenta();
    fixture.detectChanges();
    const ler = (seletor: string) => (fixture.nativeElement as HTMLElement).querySelector(seletor)!.textContent!.trim();
    expect([ler('.player-games'), ler('.champion-games'), ler('.games-total')])
      .toEqual(['1 partida', '1 partida', '1 jogo']);
    fixture.destroy();
  });

  it('histórico: "1 partida"', fakeAsync(() => {
    const antes = (window as any).electronAPI;
    const nomes = Array.from({ length: 10 }, (_, i) => `Jog ${i}`);
    const jogo = {
      gameId: 5, gameCreation: 5, gameDuration: 1800, queueId: 0, gameType: 'CUSTOM_GAME', teams: [],
      participants: nomes.map((_, i) => ({ participantId: i + 1, teamId: i < 5 ? 100 : 200, championId: 1, stats: {} })),
      participantIdentities: nomes.map((gameName, i) => ({ participantId: i + 1, player: { gameName, tagLine: 'BR1' } })),
    };
    (window as any).electronAPI = { lcu: { getMatchHistory: () => Promise.resolve({ games: { games: [jogo] } }) } };
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    spyOn(TestBed.inject(ApiService), 'isElectron').and.returnValue(true);
    const fixture = TestBed.createComponent(MatchHistoryComponent);
    const aba = fixture.componentInstance as any;
    aba.player = { id: 1, summonerName: '', gameName: 'Jog 3', tagLine: 'BR1' };
    aba.activeTab = 'riot';
    aba.loadRiotMatches();
    tick(60_000);
    fixture.detectChanges();
    expect(fixture.nativeElement.querySelector('.total-matches')?.textContent.trim()).toBe('1 partida');
    fixture.destroy();
    discardPeriodicTasks();
    (window as any).electronAPI = antes;
  }));

  it('escolha de campeão: "1 campeão encontrado"', () => {
    const { fixture, tela, texto } = criar(DraftanyModalComponent);
    spyOn(tela, 'loadanys');
    tela.champions = [{ id: 'Lux', key: '99', name: 'Lux' }];
    tela.isVisible = true;
    tela.session = { phases: [{}], currentAction: 0 };
    expect(texto('.search-results-count')).toBe('1 campeão encontrado');
    fixture.destroy();
  });

  it('confirmação do draft: "Aguardando 1 jogador"', async () => {
    const session = { id: 7, matchId: 7, actions: [], phases: [], blueTeam: [], redTeam: [], teams: { blue: { players: [] }, red: { players: [] } } };
    const { fixture, tela, http } = criar(DraftConfirmationModalComponent,
      { session, currentPlayer: ana, isVisible: true });
    fixture.detectChanges();
    // o texto é trocado logo em seguida: vale o que se mandou escrever
    const escrito = spyOn(tela.confirmationMessage, 'set').and.callThrough();
    const feito = tela.confirmFinalDraft();
    http.expectOne((r) => r.url.endsWith('/match/7/confirm-final-draft'))
      .flush({ success: true, confirmedCount: 9, totalPlayers: 10 });
    await feito;
    expect(escrito.calls.allArgs().flat()).toContain('Confirmado! Aguardando 1 jogador...');
    fixture.destroy();
  });

  it('partida encontrada: "1/10 aceitou"', () => {
    const lado = (time: number) => ({
      players: Array.from({ length: 5 }, (_, i) => ({
        summonerName: `Jog${time}${i}#BR1`, mmr: 1000,
        acceptanceStatus: time === 0 && i === 0 ? 'accepted' : 'pending',
      })),
    });
    const { fixture, texto } = criar(MatchFoundComponent, {
      matchData: { matchId: 7, phase: 'match_found', playerSide: 'blue', teams: { blue: lado(0), red: lado(1) } }, isVisible: true,
    });
    expect(texto('.acceptance-progress .progress-text')).toBe('1/10 aceitou');
    fixture.destroy();
  });
});
