import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { App } from './app';
import { appConfig } from './app.config';

// current-summoner no formato da 16.24: displayName vazio
const summoner = {
  displayName: '', gameName: 'Ana', tagLine: 'BR1', puuid: 'p', summonerId: 7,
  summonerLevel: 30, profileIconId: 1,
};
const solo = { tier: 'GOLD', division: 'IV', leaguePoints: 12, wins: 3, losses: 1 };
const semResposta = () => new Promise<never>(() => {});

describe('Elo parado (E212, E229, E233)', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;
  let elo: any;
  let avisarElo: (evento: any, dados: any) => void;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    elo = { summonerName: 'Ana#BR1', pendente: true, solo: null };
    const app = {
      isElectron: () => true,
      lcu: {
        getCurrentSummoner: async () => ({ ...summoner }),
        getCurrentRanked: semResposta, // o elo do LoL nunca responde
        getGameflowPhase: async () => 'None',
        // fora de partida o LoL responde 404: é "sem jogo", não LoL fechado
        getSession: () => Promise.reject(new Error('LCU 404')),
      },
      getLolElo: async () => elo,
      onLolElo: (ouvir: typeof avisarElo) => (avisarElo = ouvir),
    };
    // os demais canais de evento do preload não interessam aqui
    (window as any).electronAPI = new Proxy(app, {
      get: (alvo: any, nome: string) => alvo[nome] ?? (String(nome).startsWith('on') ? () => {} : undefined),
    });
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [...appConfig.providers, provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    delete (window as any).electronAPI;
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  const escoar = async () => {
    for (let i = 0; i < 5; i++) await new Promise((resolver) => setTimeout(resolver));
  };

  // responde a consulta do cadastro que a tela fez
  const cadastro = (custom_mmr: number, current_mmr = custom_mmr) => {
    const pedidos = TestBed.inject(HttpTestingController)
      .match((pedido) => pedido.url.endsWith('/player/refresh-by-display-name'));
    expect(pedidos.length).toBeGreaterThan(0);
    pedidos.forEach((p) => p.flush({ success: true, data: { custom_mmr, current_mmr } }));
  };

  async function reconhecer() {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const avisos = spyOn(app, 'addNotification').and.callThrough();
    await app.tryGetCurrentPlayerDetails();
    await escoar();
    const texto = () => {
      app.cdr.detectChanges();
      return (fixture.nativeElement.textContent as string).replace(/\s+/g, ' ');
    };
    return { app, avisos, texto };
  }

  it('reconhece sem esperar o elo, mostra o MMR do cadastro e que o elo falta', async () => {
    const { app, avisos, texto } = await reconhecer();

    expect(app.currentPlayer.displayName).toBe('Ana#BR1');
    cadastro(1700, 1400);
    expect(app.currentPlayer.currentMMR).toBe(1700);
    expect(app.currentPlayer.eloPendente).toBeTrue();
    // E296: uma frase só para todos, com o elo em uso
    expect(texto()).toContain('Elo não lido do LoL. Usando 1400 por enquanto.');
    expect(avisos.calls.allArgs().map((a) => a[1])).not.toContain('League of Legends fechado');
  });

  it('o elo lido depois atualiza a ranqueada e o MMR, mesmo para baixo', async () => {
    const { app, texto } = await reconhecer();
    cadastro(1700);

    avisarElo(null, { summonerName: 'Ana#BR1', pendente: false, solo });
    await escoar();
    cadastro(1410);

    expect(app.currentPlayer.rank).toEqual({ tier: 'GOLD', rank: 'IV', display: 'GOLD IV', lp: 12 });
    expect(app.currentPlayer.currentMMR).toBe(1410);
    expect(texto()).not.toContain('Elo não lido');
    expect(texto()).toContain('GOLD IV');
  });

  it('jogador novo sem elo lido: avisa que usa 1200, em qualquer tela', async () => {
    const { app, texto } = await reconhecer();
    cadastro(1200);

    for (const tela of ['dashboard', 'queue', 'settings']) {
      app.setCurrentView(tela);
      expect(texto()).toContain('Elo não lido do LoL. Usando 1200 por enquanto.');
    }
  });

  it('o elo de outra conta não entra', async () => {
    const { app } = await reconhecer();
    cadastro(1700);

    avisarElo(null, { summonerName: 'Bia#BR1', pendente: false, solo });
    await escoar();

    expect(app.currentPlayer.rank).toBeUndefined();
    expect(app.currentPlayer.eloPendente).toBeTrue();
  });

  it('404 na sessão do jogo fora de partida é LoL conectado sem jogo', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.isElectron = true;

    app.startLcuTelemetry();
    await escoar();
    clearInterval(app.lcuTelemetryInterval);

    expect(app.lcuStatus.isConnected).toBeTrue();
    expect(app.lcuStatus.gameflowPhase).toBe('None');
    expect(app.lcuStatus.summoner.gameName).toBe('Ana');
  });
});
