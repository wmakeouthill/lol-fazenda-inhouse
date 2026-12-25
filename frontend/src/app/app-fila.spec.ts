import { provideHttpClient, withInterceptors, HttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { App } from './app';
import { QueueComponent } from './components/queue/queue';
import { ApiService } from './services/api';
import { ElectronEventsService } from './services/electron-events.service';
import { ProfileIconService } from './services/profile-icon.service';
import { QueueStateService } from './services/queue-state';
import { nameHeaderInterceptor } from './utils/name-header.interceptor';
import { headerName, sameName } from './utils/names';

const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };

describe('Jogador, nomes e fila', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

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
  });

  const novoApp = () => TestBed.createComponent(App).componentInstance as any;

  it('E82: nome é a pessoa inteira; só um lado sem tag ignora a tag', () => {
    expect(sameName('Ana#BR1', 'Ana#EUW')).toBeFalse();
    expect(sameName('Ana#BR1', 'ana # br1')).toBeTrue();
    expect(sameName('Ana', 'Ana#EUW')).toBeTrue();
    expect(sameName('Jo\u00e3o#BR1', 'Joa\u0303o#BR1')).toBeTrue();
    expect(sameName('', '')).toBeFalse();
  });

  it('E82: a fila e o aplicativo não confundem quem só muda a tag', () => {
    const fila = TestBed.inject(QueueStateService) as any;
    expect(fila.matchPlayerIdentifiers({ summonerName: 'Ana#EUW' }, ['Ana#BR1'])).toBeFalse();
    expect(fila.matchPlayerIdentifiers({ summonerName: 'Ana#BR1' }, ['Ana#BR1'])).toBeTrue();
  });

  it('E123: nome que não cabe no cabeçalho vai codificado, em qualquer pedido', () => {
    const codificado = `utf-8''${encodeURIComponent('Łukasz#BR1')}`;
    expect(headerName('João#BR1')).toBe('João#BR1');
    expect(headerName('Łukasz#BR1')).toBe(codificado);

    const http = TestBed.inject(HttpClient);
    const controle = TestBed.inject(HttpTestingController);
    http.get('/x', { headers: { 'X-Summoner-Name': 'Łukasz#BR1' } }).subscribe();
    expect(controle.expectOne('/x').request.headers.get('X-Summoner-Name')).toBe(codificado);
  });

  it('E123: a chave de repetição não leva o nome e cabe no servidor', () => {
    const api = TestBed.inject(ApiService);
    const controle = TestBed.inject(HttpTestingController);
    api.setCurrentSummonerName('Łukasz Łukasz Łukasz#BR1');
    api.joinQueue({ ...eu, displayName: 'Łukasz#BR1', summonerName: 'Łukasz#BR1', gameName: 'Łukasz' } as any,
      { primaryLane: 'top', secondaryLane: 'mid' } as any).subscribe();
    api.acceptMatch(7, 1, 'Łukasz#BR1').subscribe();
    api.declineMatch(7, 1, 'Łukasz#BR1').subscribe();

    for (const caminho of ['queue/join', 'match/accept', 'match/decline']) {
      const chave = controle.expectOne((r) => r.url.endsWith(caminho)).request.headers.get('Idempotency-Key')!;
      expect(chave).toMatch(/^[\x20-\x7e]{1,100}$/);
    }
  });

  it('E71: o motivo do servidor chega, com o status; sem motivo, frase em português', () => {
    const api = TestBed.inject(ApiService);
    const controle = TestBed.inject(HttpTestingController);
    const erros: any[] = [];
    const aceitar = () => api.acceptMatch(7, 1, 'Ana#BR1').subscribe({ error: (e) => erros.push(e) });
    const pedido = () => controle.expectOne((r) => r.url.endsWith('match/accept'));

    aceitar();
    pedido().flush({ detail: 'Esta partida já expirou.' }, { status: 409, statusText: 'Conflict' });
    aceitar();
    pedido().flush('<html>', { status: 502, statusText: 'Bad Gateway' });

    expect(erros.map((e) => e.message)).toEqual([
      'Esta partida já expirou.',
      'Sem conexão com o servidor. Tente de novo.',
    ]);
    expect(erros[0].status).toBe(409);
  });

  it('E73: dois cliques em entrar na fila fazem um pedido só, e a recusa diz o motivo', async () => {
    const app = novoApp();
    app.currentPlayer = eu;
    const entrar = spyOn(TestBed.inject(ApiService), 'joinQueue')
      .and.returnValue(throwError(() => new Error('Você está em uma partida.')));
    const aviso = spyOn(app, 'addNotification');
    const preferencias = { primaryLane: 'top', secondaryLane: 'mid' };

    await Promise.all([app.joinQueue(preferencias), app.joinQueue(preferencias)]);

    expect(entrar).toHaveBeenCalledTimes(1);
    expect(aviso).toHaveBeenCalledOnceWith('error', 'Erro', 'Você está em uma partida.');
    await app.joinQueue(preferencias);
    expect(entrar).toHaveBeenCalledTimes(2);
  });

  it('E77: o servidor diz que não há fila: a tela sai da fila', async () => {
    const app = novoApp();
    app._isInQueueSignal.set(true);
    app.currentPlayer = eu;
    app.lastPollingStatus = 'none';
    spyOn(TestBed.inject(ApiService), 'checkSyncStatus').and.returnValue(of({ status: 'none' }));

    await app.checkSyncStatus();

    expect(app._isInQueueSignal()).toBeFalse();
  });

  it('E132: servidor fora aparece no cabeçalho e na fila; volta quando ele responde', () => {
    const app = novoApp();
    const consulta = spyOn(TestBed.inject(ApiService), 'getQueueStatus');
    app.isConnected = true;

    consulta.and.returnValue(throwError(() => new Error('fora')));
    app.refreshQueueStatus();
    expect(app.isConnected).toBeFalse();
    expect(app.queueStatus.isActive).toBeFalse();

    consulta.and.returnValue(of({ playersInQueue: 0, playersInQueueList: [], isActive: true } as any));
    app.refreshQueueStatus();
    expect(app.isConnected).toBeTrue();
  });

  it('E70: o app não desiste do servidor nem do jogador', async () => {
    const app = novoApp();
    spyOn(app, 'sleep').and.resolveTo();
    let falhas = 12;
    spyOn(TestBed.inject(ApiService), 'checkHealth').and.callFake(() =>
      falhas-- > 0 ? throwError(() => new Error('fora')) : of({ status: 'ok' }));

    await app.ensureBackendIsReady();
    expect(falhas).toBe(-1);

    let semJogador = 8;
    spyOn(TestBed.inject(ApiService), 'getCurrentPlayerDetails').and.callFake(() =>
      semJogador-- > 0
        ? throwError(() => new Error('LoL fechado'))
        : of({ success: true, data: { lcu: { summonerId: 1 } } } as any));
    const processa = spyOn(app, 'processPlayerData').and.resolveTo();

    await app.tryGetCurrentPlayerDetails();

    expect(processa).toHaveBeenCalledTimes(1);
  });

  it('E130: identificado ou voltando à fila, a consulta é feita na hora', () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const consulta = spyOn(app, 'refreshQueueStatus');
    app.currentPlayer = eu;

    TestBed.inject(ElectronEventsService).lolAccountChanged.set({ summonerName: 'Ana#BR1' });
    fixture.detectChanges();
    expect(consulta).toHaveBeenCalledTimes(1);

    app.setCurrentView('queue');
    expect(consulta).toHaveBeenCalledTimes(2);
    fixture.destroy();
  });

  it('E130: recarregado, o cartão da fila mostra as rotas com que o jogador entrou', () => {
    const fixture = TestBed.createComponent(QueueComponent);
    fixture.componentRef.setInput('currentPlayer', eu);
    fixture.componentRef.setInput('isInQueue', true);
    fixture.componentRef.setInput('queueStatus', {
      playersInQueue: 1,
      isActive: true,
      playersInQueueList: [{ summonerName: 'Ana#BR1', isCurrentPlayer: true,
        primaryLane: 'top', secondaryLane: 'mid', joinTime: new Date().toISOString() }],
    });
    fixture.detectChanges();

    expect((fixture.componentInstance as any).queuePreferences()).toEqual(
      jasmine.objectContaining({ primaryLane: 'top', secondaryLane: 'mid' }));
    fixture.destroy();
  });

  it('E124: o ícone de cada jogador é pedido uma vez, mesmo sem achar', async () => {
    const icones = TestBed.inject(ProfileIconService) as any;
    const busca = spyOn(icones, 'fetchProfileIcon').and.callFake(() => of(null));

    const primeiro = icones.getProfileIconUrl('Outro#BR1');
    primeiro.subscribe();
    const segundo = icones.getProfileIconUrl('Outro#BR1');
    segundo.subscribe();

    expect(segundo).toBe(primeiro);
    expect(busca).toHaveBeenCalledTimes(1);
  });
});
