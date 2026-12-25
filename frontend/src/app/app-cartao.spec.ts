import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, Subject } from 'rxjs';
import { App } from './app';
import { ApiService } from './services/api';
import { ElectronEventsService } from './services/electron-events.service';

// Fim de partida: o cartão do jogador mostra os números novos sem reabrir o app (E497)
describe('Cartão do jogador depois da partida', () => {
  const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1',
    currentMMR: 1212, customLp: 12, wins: 1, losses: 0 };
  const depois = { player: { custom_mmr: 1223, custom_lp: 23, custom_wins: 2, custom_losses: 0 } };
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;
  let buscar: jasmine.Spy;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
    buscar = spyOn(TestBed.inject(ApiService), 'syncPlayerWithBackend').and.returnValue(of(depois));
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  function jogando() {
    const app = TestBed.createComponent(App).componentInstance as any;
    app.currentPlayer = { ...eu };
    app.inGamePhase = true;
    app.gameData = { matchId: 7 };
    return app;
  }

  const numeros = (app: any) => [app.currentPlayer.currentMMR, app.currentPlayer.customLp,
    app.currentPlayer.wins, app.currentPlayer.losses];
  const novos = [1223, 23, 2, 0];

  it('o relato do LoL encerra a partida nesta tela', () => {
    const app = jogando();

    app.onGameComplete({ winner: 'blue' });

    expect(numeros(app)).toEqual(novos);
    expect(buscar).toHaveBeenCalledOnceWith('Ana#BR1');
  });

  it('o servidor avisa o fim (voto de outros, encerramento sozinho ou administrador)', () => {
    const app = jogando();
    app.setupElectronEventListeners();

    TestBed.inject(ElectronEventsService).gameEnded.set({ matchId: 7 });
    TestBed.tick();

    expect(numeros(app)).toEqual(novos);
  });

  it('o aviso se perdeu: a conferência periódica descobre o fim', async () => {
    const app = jogando();
    const api = TestBed.inject(ApiService);
    spyOn(api, 'getCurrentCustomSessionId').and.returnValue('s');
    spyOn(api, 'getMyActiveMatch').and.returnValue(of(null) as any);
    spyOn(api, 'getMatch').and.returnValue(of({ status: 'completed' }) as any);

    await app.reconcileActiveMatch();
    expect(buscar).not.toHaveBeenCalled(); // uma resposta sem partida ainda não é o fim
    await app.reconcileActiveMatch();

    expect(numeros(app)).toEqual(novos);
  });

  it('sair do draft não busca: partida que não foi jogada não muda pontos', () => {
    const app = jogando();
    app.inGamePhase = false;
    buscar.calls.reset();
    app.inDraftPhase = true;

    app.clearActiveStates();

    expect(buscar).not.toHaveBeenCalled();
  });

  it('a resposta da conta anterior não muda o cartão da conta nova', () => {
    const resposta = new Subject<any>();
    buscar.and.returnValue(resposta);
    const app = jogando();
    app.onGameComplete({});
    app.currentPlayer = { ...eu, gameName: 'Bia', displayName: 'Bia#BR1', summonerName: 'Bia#BR1' };

    resposta.next(depois);

    expect(numeros(app)).toEqual([1212, 12, 1, 0]);
  });
});
