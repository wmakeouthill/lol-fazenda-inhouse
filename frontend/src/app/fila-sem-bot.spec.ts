import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { NEVER, of, throwError } from 'rxjs';
import { App } from './app';
import { QueueComponent } from './components/queue/queue';
import { ApiService } from './services/api';
import { DiscordIntegrationService } from './services/discord-integration.service';

// Sem bot configurado no servidor, a fila funciona sem Discord (E499)
describe('Fila sem bot do Discord', () => {
  const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
  const semBot = { isConnected: false, status: 'not_configured', reason: 'no_token' };
  const botForaDoAr = { isConnected: false, status: 'disconnected' };
  let status: jasmine.Spy;

  beforeEach(async () => {
    await TestBed.configureTestingModule({
      imports: [QueueComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
    const api = TestBed.inject(ApiService);
    spyOn(api, 'isWebSocketConnected').and.returnValue(true);
    spyOn(api, 'connect').and.returnValue(NEVER);
    spyOn(api, 'sendWebSocketMessage');
    spyOn(api, 'isRefusedAccount').and.returnValue(false);
    spyOn(api, 'getDiscordUsers').and.returnValue(of({ users: [] }) as any);
    status = spyOn(api, 'getDiscordStatus');
  });

  function ler(resposta: any): void {
    status.and.returnValue(resposta);
    const discord = TestBed.inject(DiscordIntegrationService) as any;
    discord.lastStatusRequest = 0; // o intervalo mínimo entre leituras não é o que se testa
    discord.requestDiscordStatus();
  }

  function abrir(resposta: any) {
    status.and.returnValue(resposta);
    const fixture = TestBed.createComponent(QueueComponent);
    fixture.componentRef.setInput('currentPlayer', eu);
    const fila = fixture.componentInstance;
    const pedidos: unknown[] = [];
    fila.joinQueue.subscribe(p => pedidos.push(p));
    fixture.detectChanges();
    ler(resposta);
    fixture.detectChanges();
    const no = fixture.nativeElement as HTMLElement;
    const entrar = () => no.querySelector('.join-btn') as HTMLButtonElement;
    const confirmar = () => no.querySelector('app-lane-selector .btn-primary') as HTMLButtonElement;
    const rotas = () => {
      fila.showLaneSelector.set(true);
      fixture.detectChanges();
      const rota = (i: number) => (no.querySelectorAll('app-lane-selector .lane-button')[i] as HTMLButtonElement).click();
      rota(0);
      fixture.detectChanges();
      rota(6); // selva, na segunda lista
      fixture.detectChanges();
    };
    return { fixture, fila, no, entrar, confirmar, rotas, pedidos };
  }

  it('sem bot, entra até o fim: botão, rotas e confirmação', () => {
    const t = abrir(of(semBot));

    expect(t.entrar().disabled).toBeFalse();
    t.entrar().click();
    t.fixture.detectChanges();
    expect(t.fila.showLaneSelector()).toBeTrue();
    t.rotas();
    expect(t.confirmar().disabled).toBeFalse();
    t.confirmar().click();

    expect(t.pedidos).toEqual([{ primaryLane: 'top', secondaryLane: 'jungle' }]);
    t.fixture.destroy();
  });

  it('sem bot, diz que o Discord não está configurado, sem "fora do ar" nem "Conectado"', () => {
    const t = abrir(of(semBot));

    expect(t.no.textContent).toContain('O Discord não está configurado neste servidor. A fila funciona sem ele');
    expect(t.no.textContent).not.toContain('fora do ar');
    expect(t.no.textContent).not.toContain('Discord Conectado');
    expect(t.no.textContent).not.toContain('Discord: Conectado');
    expect(t.no.textContent).not.toContain('Ainda sem vínculo?');
    t.fixture.destroy();
  });

  for (const [caso, resposta] of [
    ['com bot fora do ar', of(botForaDoAr)],
    ['sem o campo status (servidor antigo)', of({ isConnected: false })],
    ['com erro na leitura', throwError(() => new Error('sem servidor'))],
    ['sem resposta', NEVER],
  ] as const) {
    it(`${caso}, continua bloqueado nos três pontos`, () => {
      const t = abrir(resposta);

      expect(t.entrar().disabled).toBeTrue();
      t.rotas();
      expect(t.confirmar().disabled).toBeTrue();
      t.fila.onConfirmJoinQueue({ primaryLane: 'top', secondaryLane: 'jungle' });

      expect(t.pedidos).toEqual([]);
      t.fixture.destroy();
    });
  }

  it('o bot passou a existir com o app aberto: a trava volta na leitura seguinte', () => {
    const t = abrir(of(semBot));
    expect(t.entrar().disabled).toBeFalse();

    ler(of(botForaDoAr));
    t.fixture.detectChanges();

    expect(t.entrar().disabled).toBeTrue();
    expect(t.no.textContent).toContain('fora do ar');
    t.fixture.destroy();
  });

  it('a leitura seguinte falhou: volta a bloquear', () => {
    const t = abrir(of(semBot));

    ler(throwError(() => new Error('caiu')));
    t.fixture.detectChanges();

    expect(t.entrar().disabled).toBeTrue();
    t.fixture.destroy();
  });

  it('sem bot, a aba do lobby não avisa dados em cache; com bot fora do ar, avisa (E502)', () => {
    const t = abrir(of(semBot));
    const marca = () => t.no.querySelector('.stale-indicator');
    t.fila.isDataStale.set(true); // o que o relógio de 5 s grava sem leitura nova
    t.fixture.detectChanges();
    expect(marca()).toBeNull();

    ler(of(botForaDoAr));
    t.fixture.detectChanges();

    expect(marca()).not.toBeNull();
    t.fixture.destroy();
  });

  for (const [caso, resposta, recusada] of [
    ['sem bot', of(semBot), false],
    ['bot fora do ar', of(botForaDoAr), false],
    ['conta aberta em outro computador', of(botForaDoAr), true],
  ] as const) {
    it(`${caso}: o aviso não encosta no botão de entrar (E500)`, () => {
      const t = abrir(resposta);
      t.fixture.componentRef.setInput('accountRefused', recusada);
      t.fixture.detectChanges();

      // medidas do layout: a tela entra com escala animada, que encolhe o getBoundingClientRect
      const botao = t.entrar();
      const aviso = t.no.querySelector('.join-btn + p') as HTMLElement;
      const aoLado = aviso.offsetLeft - (botao.offsetLeft + botao.offsetWidth);
      const embaixo = aviso.offsetTop - (botao.offsetTop + botao.offsetHeight);

      expect(Math.max(aoLado, embaixo)).toBeGreaterThanOrEqual(20);
      t.fixture.destroy();
    });
  }
});

// O topo do app usa a mesma frase da fila (E511)
describe('Topo do app sem bot do Discord', () => {
  beforeEach(async () => {
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  function topo(semBot: boolean): HTMLElement {
    const fixture = TestBed.createComponent(App);
    TestBed.inject(DiscordIntegrationService).noBot.set(semBot);
    (fixture.componentInstance as any).discordStatus.isConnected = false;
    fixture.detectChanges();
    return [...fixture.nativeElement.querySelectorAll('header .status')]
      .find((e: any) => e.textContent.includes('Discord')) as HTMLElement;
  }

  it('sem bot: "Discord não configurado", sem o vermelho de desconectado', () => {
    const selo = topo(true);

    expect(selo.textContent).toContain('Discord não configurado');
    expect(selo.classList).not.toContain('disconnected');
    expect(selo.classList).not.toContain('connected');
  });

  it('com bot fora do ar: continua "Discord Off" em vermelho', () => {
    const selo = topo(false);

    expect(selo.textContent).toContain('Discord Off');
    expect(selo.classList).toContain('disconnected');
  });

});
