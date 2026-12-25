import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { discardPeriodicTasks, fakeAsync, TestBed, tick } from '@angular/core/testing';
import { ApiService } from '../../services/api';
import { MatchHistoryComponent } from './match-history';

const recusado = () => Promise.reject(new Error("Error invoking remote method 'lcu:request': Error: LCU status 400: {}"));
const fechado = () => Promise.reject(new Error("Error invoking remote method 'lcu:request': Error: lockfile not found"));
const historico = (...jogos: any[]) => () => Promise.resolve({ games: { games: jogos } });
const nomes = Array.from({ length: 10 }, (_, i) => `Jog ${i}#BR1`);
const jogo = {
  gameId: 5, gameCreation: 5, gameDuration: 1800, queueId: 0, gameType: 'CUSTOM_GAME', teams: [],
  participants: nomes.map((_, i) => ({ participantId: i + 1, teamId: i < 5 ? 100 : 200, championId: 1, stats: {} })),
  participantIdentities: nomes.map((nome, i) => ({
    participantId: i + 1,
    player: { summonerName: '', gameName: nome.split('#')[0], tagLine: 'BR1' },
  })),
};

describe('histórico do LoL na aba de partidas (E415)', () => {
  let antes: any;
  beforeEach(() => (antes = (window as any).electronAPI));
  afterEach(() => ((window as any).electronAPI = antes));

  function carregar(respostas: (() => Promise<any>)[]) {
    (window as any).electronAPI = {
      lcu: { getMatchHistory: () => (respostas.length > 1 ? respostas.shift()! : respostas[0])() },
    };
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    spyOn(TestBed.inject(ApiService), 'isElectron').and.returnValue(true);
    const aba = TestBed.createComponent(MatchHistoryComponent).componentInstance as any;
    // summonerName vazio, como o LoL real devolve
    aba.player = { id: 1, summonerName: '', gameName: 'Jog 3', tagLine: 'BR1' };
    aba.loadRiotMatches();
    tick(60_000);
    discardPeriodicTasks();
    return aba;
  }

  it('recusado e vazio, depois o jogo: mostra o jogo e reconhece quem está logado sem summonerName', fakeAsync(() => {
    const aba = carregar([recusado, historico(), historico(jogo)]);

    expect(aba.error).toBeNull();
    expect(aba.riotMatches.length).toBe(1);
    const eu = [...aba.riotMatches[0].team1, ...aba.riotMatches[0].team2].filter((p: any) => p.isCurrentPlayer);
    expect(eu.map((p: any) => p.summonerName)).toEqual(['Jog 3#BR1']);
  }));

  it('vazio até o fim: estado vazio, sem afirmar que nunca jogou', fakeAsync(() => {
    const aba = carregar([historico()]);

    expect(aba.error).toBeNull();
    expect(aba.getTabEmptyDescription()).toContain('tente de novo em instantes');
  }));

  it('recusado até o fim: pede para tentar em instantes', fakeAsync(() => {
    const aba = carregar([recusado]);

    expect(aba.error).toBe('O LoL ainda está carregando o histórico. Tente de novo em instantes.');
  }));

  it('LoL fechado: texto próprio', fakeAsync(() => {
    const aba = carregar([fechado]);

    expect(aba.error).toBe('O League of Legends está fechado neste PC. Abra o LoL e tente de novo.');
  }));
});
