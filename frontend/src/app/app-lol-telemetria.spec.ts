import { TestBed } from '@angular/core/testing';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { App } from './app';
import { appConfig } from './app.config';

describe('Consultas ao LoL (E220, E222, E223)', () => {
  beforeEach(async () => {
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [...appConfig.providers, provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => delete (window as any).electronAPI);

  /** Roda 30 s de telemetria e conta as consultas feitas ao LoL. */
  async function trintaSegundos(conta: any, jogador: any) {
    const lcu = {
      getCurrentSummoner: jasmine.createSpy('conta').and.callFake(() => Promise.resolve(conta)),
      getGameflowPhase: jasmine.createSpy('fase').and.callFake(() => Promise.resolve(conta ? 'None' : null)),
      getSession: jasmine.createSpy('sessao').and.resolveTo(null),
    };
    const app = TestBed.createComponent(App).componentInstance as any;
    (window as any).electronAPI = { lcu };
    app.isElectron = true;
    jasmine.clock().install();
    try {
      app.startLcuTelemetry();
      app.currentPlayer = jogador; // identificado depois de a telemetria começar, como no app
      for (let s = 0; s < 30; s += 5) {
        for (let i = 0; i < 10; i++) await Promise.resolve();
        jasmine.clock().tick(5000);
      }
      clearInterval(app.lcuTelemetryInterval);
    } finally {
      jasmine.clock().uninstall();
    }
    return { consultas: lcu.getCurrentSummoner.calls.count(), sessoes: lcu.getSession.calls.count() };
  }

  const ana = { gameName: 'Ana', tagLine: 'BR1' };

  it('E220: com o LoL fechado, uma a cada 15 s', async () => {
    expect((await trintaSegundos(null, null)).consultas).toBe(3);
  });

  it('E220: jogador já identificado, uma a cada 15 s', async () => {
    expect((await trintaSegundos(ana, ana)).consultas).toBe(3);
  });

  it('E220: LoL aberto e jogador por identificar, uma a cada 5 s', async () => {
    expect((await trintaSegundos(ana, null)).consultas).toBe(7);
  });

  it('E222 e E223: a sessão do jogo não é pedida', async () => {
    expect((await trintaSegundos(ana, ana)).sessoes).toBe(0);
  });
});
