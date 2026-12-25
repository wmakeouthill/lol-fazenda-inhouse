import { HttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { App } from './app';
import { appConfig } from './app.config';
import { LeaderboardComponent } from './components/leaderboard/leaderboard';
import { ApiService } from './services/api';
import { ChampionService } from './services/champion.service';

const ana = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
const bia = { id: 2, gameName: 'Bia', tagLine: 'BR1', displayName: 'Bia#BR1', summonerName: 'Bia#BR1' };

describe('Administrador na tela (E171 a E173)', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App, LeaderboardComponent],
      providers: [...appConfig.providers, provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    delete (window as any).electronAPI;
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  const novoApp = () => TestBed.createComponent(App).componentInstance as any;

  it('o identificador da sessão vai só para o servidor do app', () => {
    const http = TestBed.inject(HttpClient);
    const controle = TestBed.inject(HttpTestingController);
    (window as any).electronAPI = {
      getBackendApiUrl: () => 'http://127.0.0.1:1/api/',
      getSessionContext: () => ({ customSessionId: 'sessao-1' }),
    };
    const cabecalho = (url: string) => {
      http.get(url).subscribe();
      return controle.expectOne(url).request.headers.get('X-Custom-Session-Id');
    };

    expect(cabecalho('http://127.0.0.1:1/api/admin/settings')).toBe('sessao-1');
    expect(cabecalho('http://127.0.0.1:1/apiOutra')).toBeNull();
    expect(cabecalho('https://ddragon.leagueoflegends.com/api/versions.json')).toBeNull();
  });

  it('E172: os botões saem da consulta do próprio status, sem baixar a lista', () => {
    const api = TestBed.inject(ApiService);
    const status = spyOn(api, 'checkSpecialUserStatus').and.callFake(
      (nome: string) => of(nome.toLowerCase().startsWith('ana')),
    );
    spyOn(api, 'getConfigSettings').and.returnValue(of({ settings: {} }));
    const app = novoApp();

    app.currentPlayer = ana;
    app.isSpecialUser();
    expect(app.isSpecialUser()).toBeTrue();
    expect(app.isSpecialUser()).toBeTrue();
    expect(status).toHaveBeenCalledTimes(1);

    app.currentPlayer = bia;
    app.isSpecialUser();
    expect(app.isSpecialUser()).toBeFalse();

    // entrar nas configurações pergunta de novo (quem saiu da lista perde os botões)
    status.calls.reset();
    app.currentPlayer = ana;
    app.isSpecialUser();
    app.setCurrentView('settings');
    app.isSpecialUser();
    expect(status.calls.count()).toBe(2);
  });

  it('E173: simular sem estar na lista não põe o jogador nela', async () => {
    const api = TestBed.inject(ApiService);
    const controle = TestBed.inject(HttpTestingController);
    spyOn(api, 'checkSpecialUserStatus').and.returnValue(of(false));
    const avisos: string[] = [];
    const app = novoApp();
    app.addNotification = (_: string, __: string, texto: string) => avisos.push(texto);
    app.currentPlayer = ana;

    void app.simulateLastMatch();
    await new Promise((feito) => setTimeout(feito));

    expect(controle.match((pedido) => pedido.method === 'POST').length).toBe(0);
    expect(avisos).toEqual(['Só quem está na lista de special users pode simular partidas.']);
  });

  it('E453: sem resposta, não diz que falta permissão nem mostra os botões', async () => {
    const api = TestBed.inject(ApiService);
    const controle = TestBed.inject(HttpTestingController);
    spyOn(api, 'checkSpecialUserStatus').and.returnValue(throwError(() => new Error('500')));
    const avisos: string[] = [];
    const app = novoApp();
    app.addNotification = (_: string, __: string, texto: string) => avisos.push(texto);
    app.currentPlayer = ana;

    expect(app.isSpecialUser()).toBeFalse();
    void app.simulateLastMatch();
    await new Promise((feito) => setTimeout(feito));

    expect(controle.match((pedido) => pedido.method === 'POST').length).toBe(0);
    expect(avisos).toEqual(['Não deu para conferir se você é administrador. Tente de novo.']);
  });

  it('E334: zerar a contagem dos bots chama só a rota que existe, e não há botão de apagar partidas', () => {
    const api = TestBed.inject(ApiService);
    spyOn(api, 'checkSpecialUserStatus').and.returnValue(of(true));
    spyOn(api, 'getConfigSettings').and.returnValue(of({ settings: {} }));
    const controle = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.currentPlayer = { ...ana, rank: undefined };
    app.setCurrentView('settings');
    fixture.detectChanges();
    const texto = fixture.nativeElement.textContent as string;
    expect(texto).toContain('Resetar Contador de Bots');
    expect(texto).not.toContain('Limpar Partidas de Teste');
    controle.match(() => true);

    app.resetBotCounter();
    const pedido = controle.expectOne((p) => p.method === 'POST');
    expect(pedido.request.url).toMatch(/\/admin\/reset-bot-counter$/);
    pedido.flush('erro', { status: 500, statusText: 'x' });

    expect(controle.match((p) => p.method === 'POST')).toEqual([]);
  });

  it('E172: segredo já configurado aparece como tal, com o campo vazio', () => {
    const api = TestBed.inject(ApiService);
    spyOn(api, 'checkSpecialUserStatus').and.returnValue(of(true));
    spyOn(api, 'getConfigSettings').and.returnValue(of({
      settings: { discord_token: '', riot_api_key: '' },
      configured: ['discord_token', 'riot_api_key'],
    }));
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.currentPlayer = { ...ana, rank: undefined };
    app.setCurrentView('settings');
    app.loadConfigFromDatabase();
    fixture.detectChanges();

    for (const id of ['riotApiKey', 'discordBotToken']) {
      const campo = fixture.nativeElement.querySelector(`#${id}`) as HTMLInputElement;
      expect(campo.placeholder).withContext(id).toContain('Já configurado');
    }
  });

  it('E171: no ranking, recalcular só para a lista; tentar de novo só relê', () => {
    spyOn(TestBed.inject(ChampionService), 'preloadChampions').and.returnValue(of(true));
    const controle = TestBed.inject(HttpTestingController);
    const fixture = TestBed.createComponent(LeaderboardComponent);
    const botoes = () => fixture.nativeElement.querySelectorAll('.refresh-total-btn, .refresh-btn').length;
    fixture.detectChanges();
    controle.match(() => true).forEach((pedido) => pedido.flush('erro', { status: 500, statusText: 'x' }));
    expect(botoes()).toBe(0);
    fixture.componentRef.setInput('canRecalculate', true);
    fixture.detectChanges();
    expect(botoes()).toBe(2);

    const tela = fixture.componentInstance;
    tela.isLoading = false;
    tela.error = 'falhou';
    fixture.componentRef.setInput('canRecalculate', false);
    fixture.detectChanges();
    const tentar = fixture.nativeElement.querySelector('.retry-btn') as HTMLButtonElement;
    expect(Array.from(tentar.classList)).toEqual(jasmine.arrayContaining(['btn', 'btn-primary'])); // E320
    tentar.click();

    const pedidos = controle.match(() => true).map((p) => `${p.request.method} ${p.request.url}`);
    expect(pedidos.filter((p) => p.startsWith('POST'))).toEqual([]);
    expect(pedidos.some((p) => p.includes('participants-leaderboard'))).toBeTrue();
  });
});
