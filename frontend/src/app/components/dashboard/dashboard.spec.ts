import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { discardPeriodicTasks, fakeAsync, TestBed, tick } from '@angular/core/testing';
import { of, Subject, throwError } from 'rxjs';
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

  it('E288: o painel mostra a atividade vazia, nunca partidas de exemplo', fakeAsync(() => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(nada);
    const tela = painel();
    tick(60_000);
    discardPeriodicTasks();
    expect(tela.recentMatches).toEqual([]);
    expect(tela.matchHistoryError).toBeNull();
  }));

  it('E288: sem o LoL, diz que o histórico está indisponível e não inventa', () => {
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(throwError(() => new Error('lockfile not found')));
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

// Ao abrir o app o mesmo jogador chega mais de uma vez, como objeto novo (E336)
describe('Atividade Recente ao abrir o app', () => {
  let pedidos: { nome: string; resposta: Subject<any> }[];

  beforeEach(() => {
    jasmine.clock().install();
    jasmine.clock().mockDate(new Date(2026, 11, 25, 12, 0, 0));
    TestBed.configureTestingModule({
      providers: [provideHttpClient(), provideHttpClientTesting()],
    });
    const api = TestBed.inject(ApiService);
    pedidos = [];
    spyOn(api, 'getCustomMatches').and.callFake((nome: string) => {
      const resposta = new Subject<any>();
      pedidos.push({ nome, resposta });
      return resposta;
    });
    spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(throwError(() => new Error('lockfile not found')));
    spyOn(api, 'getCustomMatchesCount').and.returnValue(of({ success: true, count: 1 }));
    spyOn(api, 'getLeaderboard').and.returnValue(of({ success: true, data: [] }));
    spyOn(TestBed.inject(ChampionService), 'isLoaded').and.returnValue(true);
  });

  afterEach(() => jasmine.clock().uninstall());

  function abrir() {
    const fixture = TestBed.createComponent(DashboardComponent);
    const tela = fixture.componentInstance as any;
    const chega = (player: any) => {
      fixture.componentRef.setInput('player', player);
      fixture.detectChanges();
    };
    const responde = (pedido: number) => {
      pedidos[pedido].resposta.next({
        success: true,
        matches: [{ id: pedido + 1, winnerTeam: 'team1', team1_players: [pedidos[pedido].nome],
          team2_players: [], created_at: new Date().toISOString() }],
      });
      fixture.detectChanges();
    };
    const lidas = () => tela.recentMatches.map((m: any) => m.id);
    fixture.detectChanges(); // o app abre antes de saber quem é o jogador
    return { tela, chega, responde, lidas };
  }

  it('o jogador chega duas vezes seguidas: uma busca, e a lista aparece', () => {
    const { tela, chega, responde, lidas } = abrir();

    chega({ ...eu });
    chega({ ...eu, currentMMR: 1200 });
    jasmine.clock().tick(100);

    expect(pedidos.map((p) => p.nome)).toEqual(['Ana#BR1']);
    responde(0);
    expect(lidas()).toEqual([1]);
    expect(tela.getTodayWins()).toBe(1);
    expect(tela.getCurrentStreak()).toBe(1);
  });

  it('o primeiro objeto chega incompleto e o completo logo depois: vale o completo', () => {
    const { chega, responde, lidas } = abrir();

    chega({ id: 1 });
    jasmine.clock().tick(100);
    chega({ ...eu });
    jasmine.clock().tick(100);

    expect(pedidos.map((p) => p.nome)).toEqual(['1', 'Ana#BR1']);
    responde(1);
    responde(0); // a resposta do incompleto chega depois e não apaga
    expect(lidas()).toEqual([2]);
  });

  it('a primeira busca falha e o jogador chega de novo: busca outra vez', () => {
    const { tela, chega, responde, lidas } = abrir();
    chega({ ...eu });
    jasmine.clock().tick(100);
    pedidos[0].resposta.error(new Error('sem rede'));
    expect(tela.matchHistoryError).not.toBeNull();

    chega({ ...eu });
    jasmine.clock().tick(100);

    expect(pedidos.length).toBe(2);
    responde(1);
    expect(lidas()).toEqual([2]);
    expect(tela.matchHistoryError).toBeNull();
  });

  it('na troca de conta, a resposta atrasada da anterior não aparece na nova', () => {
    const { chega, responde, lidas } = abrir();
    chega({ ...eu });
    jasmine.clock().tick(100);
    chega({ id: 2, gameName: 'Bia', tagLine: 'BR1', summonerName: 'Bia#BR1' });
    jasmine.clock().tick(100);

    expect(pedidos.map((p) => p.nome)).toEqual(['Ana#BR1', 'Bia#BR1']);
    responde(0);
    expect(lidas()).toEqual([]);
    responde(1);
    expect(lidas()).toEqual([2]);
  });
});

// Logo depois de abrir, o LoL recusa o histórico ou o devolve vazio (E417)
describe('Atividade Recente com o LoL ainda carregando', () => {
  const recusado = throwError(() => new Error('LCU status 400: {}'));
  const comJogo = of({ success: true, matches: [{ gameId: 7, gameCreation: 1, gameDuration: 900 }] });
  let doBanco: any;
  let lidas: jasmine.Spy;

  function painel(respostas: any[]) {
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
    const api = TestBed.inject(ApiService);
    doBanco = spyOn(api, 'getCustomMatches').and.returnValue(nada);
    lidas = spyOn(api, 'getLCUMatchHistoryAll')
      .and.callFake(() => (respostas.length > 1 ? respostas.shift() : respostas[0]));
    spyOn(api, 'getCustomMatchesCount').and.returnValue(of({ success: true, count: 0 }));
    spyOn(api, 'getLeaderboard').and.returnValue(of({ success: true, data: [] }));
    spyOn(TestBed.inject(ChampionService), 'isLoaded').and.returnValue(true);
    const fixture = TestBed.createComponent(DashboardComponent);
    const tela = fixture.componentInstance as any;
    tela.player = eu;
    tela.loadRecentMatches();
    const tela_ = () => {
      fixture.detectChanges();
      return fixture.nativeElement as HTMLElement;
    };
    return { fixture, tela, html: tela_ };
  }

  it('E417: clicar em "Tentar Novamente" busca de novo depois da recusa', fakeAsync(() => {
    const respostas: any[] = [recusado];
    const { tela, html } = painel(respostas);
    tick(60_000);
    expect(tela.matchHistoryError).toBe('Histórico indisponível no momento.');

    respostas[0] = comJogo;
    const botao = Array.from(html().querySelectorAll('button'))
      .find(b => b.textContent!.includes('Tentar Novamente'))!;
    botao.click();
    tick(60_000);
    discardPeriodicTasks();

    expect(tela.recentMatches.length).toBe(1);
    expect(tela.matchHistoryError).toBeNull();
  }));

  it('E417: vazio e recusado, depois o jogo: mostra o jogo sem ninguém clicar', fakeAsync(() => {
    const { tela } = painel([nada, recusado, comJogo]);
    tick(60_000);
    discardPeriodicTasks();

    expect(tela.recentMatches.length).toBe(1);
    expect(tela.matchHistoryError).toBeNull();
  }));

  it('E417: vazio até o fim não trata a pessoa como quem nunca jogou', fakeAsync(() => {
    const { html } = painel([nada]);
    tick(60_000);
    discardPeriodicTasks();
    const texto = html().textContent!.replace(/\s+/g, ' ');

    expect(texto).toContain('O LoL não trouxe partidas no histórico.');
    expect(texto).not.toContain('Jogue algumas partidas');
  }));

  it('E417: na troca de conta durante a insistência, a leitura da anterior não entra', fakeAsync(() => {
    const { tela } = painel([nada, comJogo]);
    tick(1_000);

    doBanco.and.returnValue(of({ success: true, matches: [{ id: 99, winnerTeam: 'team1',
      team1_players: ['Bia#BR1'], team2_players: [], created_at: new Date().toISOString() }] }));
    tela.player = { id: 2, gameName: 'Bia', tagLine: 'BR1', summonerName: 'Bia#BR1' };
    tela.ngOnChanges();
    tick(60_000);
    discardPeriodicTasks();

    expect(lidas.calls.count()).toBe(1);
    expect(tela.recentMatches.map((m: any) => m.id)).toEqual([99]);
  }));

  it('E417: sair do painel durante a insistência encerra a busca', fakeAsync(() => {
    const { fixture, tela } = painel([nada, comJogo]);
    tick(1_000);

    fixture.destroy();
    tick(60_000);
    discardPeriodicTasks();

    expect(lidas.calls.count()).toBe(1);
    expect(tela.recentMatches).toEqual([]);
  }));
});

// "Nenhuma partida recente" só depois de alguém responder que não há (E427)
describe('Atividade Recente antes da primeira resposta', () => {
  for (const campeoesProntos of [true, false]) {
    it(`E427: carregando, sem piscar "nenhuma partida" (campeões ${campeoesProntos ? 'já' : 'ainda não'} carregados)`, fakeAsync(() => {
      TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
      const api = TestBed.inject(ApiService);
      const banco = new Subject<any>();
      const campeoes = new Subject<any>();
      spyOn(api, 'getCustomMatches').and.returnValue(banco);
      spyOn(api, 'getLCUMatchHistoryAll').and.returnValue(nada);
      spyOn(api, 'getCustomMatchesCount').and.returnValue(of({ success: true, count: 0 }));
      spyOn(api, 'getLeaderboard').and.returnValue(of({ success: true, data: [] }));
      spyOn(TestBed.inject(ChampionService), 'isLoaded').and.returnValue(campeoesProntos);
      spyOn(TestBed.inject(ChampionService), 'preloadChampions').and.returnValue(campeoes);
      const fixture = TestBed.createComponent(DashboardComponent);
      const texto = () => {
        fixture.detectChanges();
        return (fixture.nativeElement as HTMLElement).textContent!;
      };
      const carregando = () => {
        const agora = texto();
        expect(agora).toContain('Carregando histórico de partidas');
        expect(agora).not.toContain('Nenhuma partida recente');
      };

      fixture.componentRef.setInput('player', eu);
      carregando(); // antes de a busca começar
      campeoes.next({});
      tick(100);
      carregando(); // o servidor ainda não respondeu
      banco.next({ success: true, matches: [] });
      carregando(); // o LoL veio vazio: ainda insiste
      tick(60_000);
      discardPeriodicTasks();

      expect(texto()).toContain('Nenhuma partida recente encontrada');
      expect(texto()).not.toContain('Carregando histórico de partidas');
    }));
  }
});
