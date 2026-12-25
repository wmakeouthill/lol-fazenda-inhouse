import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { App } from '../../app';
import { ApiService } from '../../services/api';
import { ChampionService } from '../../services/champion.service';
import { DiscordIntegrationService } from '../../services/discord-integration.service';
import { MatchHistoryComponent } from '../match-history/match-history';
import { DashboardComponent } from './dashboard';

const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', summonerName: 'Ana#BR1' } as any;
const nada = of({ success: true, matches: [] });

describe('Conta sem partidas', () => {
  let api: ApiService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    api = TestBed.inject(ApiService);
    spyOn(api, 'getCustomMatches').and.returnValue(nada);
  });

  const painel = () => {
    const tela = TestBed.createComponent(DashboardComponent).componentInstance;
    tela.player = eu;
    tela.loadRecentMatches();
    return tela;
  };

  it('E288: o painel mostra a atividade vazia, nunca partidas de exemplo', () => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(nada);
    const tela = painel();
    expect(tela.recentMatches).toEqual([]);
    expect(tela.matchHistoryError).toBeNull();
  });

  it('E288: sem o LoL, diz que o histórico está indisponível e não inventa', () => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(throwError(() => new Error('LoL fechado')));
    const tela = painel();
    expect(tela.recentMatches).toEqual([]);
    expect(tela.matchHistoryError).toBe('Histórico indisponível no momento.');
  });

  it('E290: enquanto a conta é identificada, o painel não manda configurar os dados', () => {
    const fixture = TestBed.createComponent(DashboardComponent);
    const texto = () => (fixture.nativeElement as HTMLElement).textContent;
    fixture.componentRef.setInput('identifying', true);
    fixture.detectChanges();
    expect(texto()).toContain('Identificando sua conta');
    expect(texto()).not.toContain('Configure seus dados');

    fixture.componentRef.setInput('identifying', false);
    fixture.detectChanges();
    expect(texto()).toContain('Configure seus dados');
  });

  it('E290: antes da primeira resposta o Discord não é dado como desligado', () => {
    const vistos: boolean[] = [];
    TestBed.inject(DiscordIntegrationService).onConnectionChange().subscribe(v => vistos.push(v));
    expect(vistos).toEqual([]);
    expect((TestBed.createComponent(App).componentInstance as any).discordStatus.isConnected).toBeNull();
  });

  it('E289: histórico sem partidas é o estado vazio, não um erro', () => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(nada);
    const tela = TestBed.createComponent(MatchHistoryComponent).componentInstance;
    tela.player = eu;
    tela.loadCustomMatches();
    expect(tela.error).toBeNull();
    tela.loadRiotMatches();
    expect(tela.error).toBeNull();
  });
});

// Atividade Recente pelo que o servidor manda (E330)
describe('Atividade Recente', () => {
  let api: ApiService;

  beforeEach(() => {
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    api = TestBed.inject(ApiService);
    spyOn(TestBed.inject(ChampionService), 'getChampionName').and.callFake((id: number) => (id === 32 ? 'Amumu' : ''));
  });

  const partida = (extra: any = {}) => ({
    id: 1,
    winnerTeam: 'team1',
    team1_players: ['Ana#BR1', 'Bia#BR1'],
    team2_players: ['Joana#BR1', 'Caio#BR1'],
    lpChanges: { 'Joana#BR1': -12, 'ana#br1': 10 },
    duration: 1400,
    created_at: new Date().toISOString(),
    participantsData: [
      { summonerName: 'Joana#BR1', championId: 1, kills: 9, deaths: 9, assists: 9 },
      { summonerName: 'Ana#BR1', championId: 32, kills: 3, deaths: 1, assists: 7 },
    ],
    ...extra,
  });

  function painel(partidas: any[]) {
    const pedido = spyOn(api, 'getCustomMatches').and.returnValue(of({ success: true, matches: partidas }));
    const fixture = TestBed.createComponent(DashboardComponent);
    const tela = fixture.componentInstance as any;
    tela.player = eu;
    tela.loadRecentMatches();
    fixture.detectChanges();
    return { tela, pedido, texto: () => (fixture.nativeElement as HTMLElement).textContent!.replace(/\s+/g, ' ') };
  }

  it('E330: vitória, LP, duração e campeão vêm do servidor', () => {
    const { tela } = painel([partida()]);

    expect(tela.recentMatches[0]).toEqual(jasmine.objectContaining({
      isVictory: true, mmrChange: 10, duration: 1400, champion: 'Amumu', kda: '3/1/7',
    }));
  });

  it('E330: o Histórico lê a mesma partida do mesmo jeito, sem confundir Ana com Joana', () => {
    const tela = TestBed.createComponent(MatchHistoryComponent).componentInstance as any;
    tela.player = eu;
    const comTimes = partida({
      participantsData: [
        { summonerName: 'Joana#BR1', championId: 1, teamId: 200, kills: 9, deaths: 9, assists: 9 },
        { summonerName: 'Ana#BR1', championId: 32, teamId: 100, kills: 3, deaths: 1, assists: 7 },
      ],
    });

    const [lida] = tela.mapApiMatchesToModel([comTimes]);

    expect(lida.playerStats).toEqual(jasmine.objectContaining({ championId: 32, isWin: true, lpChange: 10, kills: 3 }));
  });

  it('E330: no Histórico, partida sem duração não vira 25 minutos', () => {
    const tela = TestBed.createComponent(MatchHistoryComponent).componentInstance as any;
    tela.player = eu;

    const [lida] = tela.mapApiMatchesToModel([partida({ duration: null })]);

    expect(tela.getMatchDuration(lida)).toBe('—');
  });

  // sem a lista da Riot o serviço de verdade responde "Champion 32", nunca vazio
  const semListaDaRiot = () => (TestBed.inject(ChampionService).getChampionName as jasmine.Spy).and.callThrough();
  const ana = (championName: string) =>
    partida({ participantsData: [{ summonerName: 'Ana#BR1', championId: 32, teamId: 100, championName }] });

  it('E501: sem a lista da Riot, a Atividade Recente usa o nome que o servidor mandou', () => {
    semListaDaRiot();

    expect(painel([ana('Amumu')]).tela.recentMatches[0].champion).toBe('Amumu');
  });

  it('E501: sem a lista da Riot, o Histórico também', () => {
    semListaDaRiot();
    const tela = TestBed.createComponent(MatchHistoryComponent).componentInstance as any;
    tela.player = eu;

    const [lida] = tela.mapApiMatchesToModel([ana('Amumu')]);

    expect(lida.playerStats.championName).toBe('Amumu');
    expect(lida.team1[0].championName).toBe('Amumu');
  });

  it('E501: nome gravado que é só o número cede ao da lista', () => {
    expect(painel([ana('Champion 32')]).tela.recentMatches[0].champion).toBe('Amumu');
  });

  it('E330: sem dado aparece traço, sem pontos nem campeão inventados', () => {
    const { tela, texto } = painel([partida({
      winnerTeam: null, lpChanges: null, duration: null, participantsData: null,
      pickBanData: { teams: { blue: { players: [{ summonerName: 'Bia#BR1', championId: 32 }] } } },
    })]);

    expect(tela.recentMatches[0]).toEqual(jasmine.objectContaining({
      isVictory: null, mmrChange: null, duration: null, champion: '—', kda: '—',
    }));
    expect(texto()).not.toContain('Derrota');
    expect(texto()).not.toContain('-10');
  });

  it('E330: vitórias de hoje e a sequência não param nas três da lista', () => {
    const { tela, pedido } = painel([1, 2, 3, 4, 5].map((id) => partida({ id })));

    expect(pedido).toHaveBeenCalledWith('Ana#BR1', 0, 20);
    expect(tela.getTodayWins()).toBe(5);
    expect(tela.getCurrentStreak()).toBe(5);
    expect(tela.getStreakType()).toBe('vitórias seguidas');
  });
});
