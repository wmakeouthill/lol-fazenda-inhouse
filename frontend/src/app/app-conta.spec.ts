import { provideHttpClient, withInterceptors } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { firstValueFrom, of } from 'rxjs';
import { App } from './app';
import { ApiService } from './services/api';
import { ElectronEventsService } from './services/electron-events.service';
import { nameHeaderInterceptor } from './utils/name-header.interceptor';

// Quem é o jogador no app: só o LoL deste PC diz (E138, E147)
describe('Conta do jogador', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;
  const conta = (nome: string) => ({ data: { lcu: { summonerId: 1, gameName: nome, tagLine: 'BR1' } }, success: true });

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(withInterceptors([nameHeaderInterceptor])), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
    delete (window as any).electronAPI;
  });

  it('E138: LoL trocou de conta com o app aberto: a tela recomeça, sem perguntar ao servidor', () => {
    (window as any).electronAPI = { isElectron: () => false };
    const recarrega = spyOn(App.prototype as any, 'reloadApp');
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const http = TestBed.inject(HttpTestingController);
    const eventos = TestBed.inject(ElectronEventsService);
    spyOn(app.apiService, 'isElectron').and.returnValue(true);
    app.apiService.setCurrentSummonerName('Antiga#BR1');
    app.currentPlayer = { gameName: 'Antiga', tagLine: 'BR1' };

    eventos.lolAccountChanged.set({ summonerName: 'Antiga#BR1' });
    fixture.detectChanges();
    expect(recarrega).not.toHaveBeenCalled();

    eventos.lolAccountChanged.set({ summonerName: 'Nova#BR1' });
    fixture.detectChanges();
    expect(recarrega).toHaveBeenCalledTimes(1);
    http.expectNone((pedido) => pedido.url.includes('current-details'));
    fixture.destroy();
  });

  it('E138: leitura atrasada do LoL da conta antiga não entra na tela', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const leituras = [conta('Antiga'), conta('Nova')];
    spyOn(app.apiService, 'getCurrentPlayerDetails').and.callFake(() => of(leituras.shift() ?? conta('Nova')));
    spyOn(app, 'sleep').and.resolveTo();
    spyOn(app, 'identifyCurrentPlayerOnConnect');
    spyOn(app, 'syncPlayerDataInBackground');
    TestBed.inject(ElectronEventsService).lolAccountChanged.set({ summonerName: 'Nova#BR1' });
    fixture.detectChanges();

    await app.tryGetCurrentPlayerDetails();

    expect(app.currentPlayer.displayName).toBe('Nova#BR1');
    fixture.destroy();
  });

  it('E147: conta aberta em outro computador: entrar na fila diz isso, sem mandar pedido', async () => {
    (window as any).electronAPI = { isElectron: () => false, getSessionContext: () => ({ recusada: 'Ana#BR1' }) };
    const api = TestBed.inject(ApiService);
    spyOn(api as any, 'isElectron').and.returnValue(true);

    const pedido = firstValueFrom(api.joinQueue({ displayName: 'Ana#BR1' } as any));

    await expectAsync(pedido).toBeRejectedWithError('Esta conta já está aberta em outro computador.');
    TestBed.inject(HttpTestingController).expectNone((p) => p.url.includes('/queue/join'));
  });

  it('E316: o cartão mostra o LP como LP, o MMR como MMR e as partidas da casa', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    // o que o servidor manda: wins/losses são da ranqueada do LoL, custom_* são da casa
    const cadastro = { custom_mmr: 1532, custom_lp: 32, custom_wins: 2, custom_losses: 1, wins: 0, losses: 0 };
    const cartao = () => [app.currentPlayer.currentMMR, app.currentPlayer.customLp, app.currentPlayer.wins, app.currentPlayer.losses];
    spyOn(app, 'identifyCurrentPlayerOnConnect');
    const sincroniza = spyOn(app.apiService, 'syncPlayerWithBackend').and.returnValue(of({ success: false }));

    await app.processPlayerData({ ...conta('Ana'), player: cadastro });
    expect(cartao()).toEqual([1532, 32, 2, 1]);

    sincroniza.and.returnValue(of({ success: true, player: { ...cadastro, custom_lp: 0, custom_wins: 3 } }));
    app.syncPlayerDataInBackground('Ana#BR1');
    expect(cartao()).toEqual([1532, 0, 3, 1]);
    fixture.destroy();
  });

  it('E147: aberta a tela já recusada, o aviso aparece', async () => {
    (window as any).electronAPI = { isElectron: () => false, getSessionContext: () => ({ recusada: 'Ana#BR1' }) };
    const aviso = spyOn(App.prototype as any, 'addNotification');
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    spyOn(app.apiService, 'getCurrentPlayerDetails').and.returnValue(of(conta('Ana')));
    spyOn(app, 'identifyCurrentPlayerOnConnect');
    spyOn(app, 'syncPlayerDataInBackground');

    await app.tryGetCurrentPlayerDetails();

    expect(aviso).toHaveBeenCalledWith('warning', 'Conta em uso', 'Esta conta já está aberta em outro computador.');
    fixture.destroy();
  });
});
