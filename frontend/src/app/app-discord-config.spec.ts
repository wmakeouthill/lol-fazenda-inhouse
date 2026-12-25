import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, throwError } from 'rxjs';
import { App } from './app';
import { appConfig } from './app.config';

describe('Configuração do Discord (E240, E253 a E255)', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [...appConfig.providers, provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  function abrir() {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const avisos = spyOn(app, 'addNotification');
    spyOn(app, 'loadDiscordSettings');
    const ultimo = () => avisos.calls.mostRecent().args as unknown as string[];
    return { fixture, app, avisos, ultimo };
  }

  // o erro como o ApiService o entrega: o motivo do servidor na mensagem
  const recusa = (motivo: string, status = 400) =>
    throwError(() => Object.assign(new Error(motivo), { status }));

  it('servidor vazio fala do servidor, não do canal', () => {
    const { app, ultimo } = abrir();
    app.settingsForm.discordChannel = '';
    app.settingsForm.discordGuildId = '';

    app.updateDiscordChannel();

    expect(ultimo()[1]).toBe('Servidor vazio');
  });

  it('servidor, canal ou token recusado: mostra o motivo e nunca diz que configurou', () => {
    const { app, avisos, ultimo } = abrir();
    app.settingsForm.discordGuildId = '1';
    app.settingsForm.discordChannel = '2';
    app.settingsForm.discordBotToken = 'x';

    spyOn(app.apiService, 'setDiscordChannel').and.returnValue(recusa('ID de canal inválido'));
    app.updateDiscordChannel();
    expect(ultimo().slice(0, 3)).toEqual(['error', 'Erro na Configuração', 'ID de canal inválido']);

    spyOn(app.apiService, 'setDiscordBotToken').and.returnValue(recusa('O Discord recusou o token'));
    app.updateDiscordBotToken();
    expect(ultimo().slice(0, 3)).toEqual(['error', 'Erro na Configuração', 'O Discord recusou o token']);

    expect(avisos.calls.allArgs().map((a) => a[0])).not.toContain('success');
  });

  it('o aviso de sucesso é o que o servidor disse, não um texto fixo', () => {
    const { app, ultimo } = abrir();
    app.settingsForm.discordGuildId = '1';
    app.settingsForm.discordChannel = '2';
    app.settingsForm.discordBotToken = 'x';
    const aviso = 'gravado, mas o servidor usa o da variável de ambiente';

    spyOn(app.apiService, 'setDiscordChannel').and.returnValue(of({ message: `Canal ${aviso}` }));
    app.updateDiscordChannel();
    expect(ultimo()[2]).toBe(`Canal ${aviso}`);

    spyOn(app.apiService, 'setDiscordBotToken').and.returnValue(of({ message: `Token ${aviso}` }));
    app.updateDiscordBotToken();
    expect(ultimo()[2]).toBe(`Token ${aviso}`);
  });

  it('erro 500 ao salvar o canal não vira sucesso por conferência posterior', () => {
    jasmine.clock().install();
    try {
      const { app, avisos } = abrir();
      app.settingsForm.discordGuildId = '1';
      app.settingsForm.discordChannel = '2';
      spyOn(app.apiService, 'setDiscordChannel').and.returnValue(recusa('Não foi possível concluir.', 500));

      app.updateDiscordChannel();
      jasmine.clock().tick(5000);

      expect(avisos.calls.allArgs().map((a) => a[0])).toEqual(['error']);
    } finally {
      jasmine.clock().uninstall();
    }
  });

  it('a situação mostra o nome que o servidor informa', () => {
    const { app } = abrir();
    spyOn(app.apiService, 'getDiscordStatus').and.returnValue(of({ isConnected: true, username: 'RoboDaCasa#0001' }));
    spyOn(app.apiService, 'getDiscordUsers').and.returnValue(of({ users: [] }));
    spyOn(app.discordService, 'checkConnection');

    app.setupDiscordStatusListener();
    app.discordService.requestDiscordStatus();

    expect(app.discordStatus.botUsername).toBe('RoboDaCasa#0001');
  });

  it('bot sem permissão: a tela diz o que o Discord recusa, e tira o aviso quando volta (E243)', () => {
    const { fixture, app } = abrir();
    const motivo = 'O bot está sem permissão para mover pessoas entre canais.';
    const situacao = spyOn(app.apiService, 'getDiscordStatus');
    spyOn(app.apiService, 'getDiscordUsers').and.returnValue(of({ users: [] }));
    spyOn(app.discordService, 'checkConnection');
    app.setupDiscordStatusListener();
    const aviso = () => {
      fixture.detectChanges();
      return (fixture.nativeElement as HTMLElement).querySelector('.aviso-discord')?.textContent ?? '';
    };
    const conferir = (problem: string | null) => {
      situacao.and.returnValue(of({ isConnected: true, username: 'RoboDaCasa#0001', problem }));
      app.discordService.lastStatusRequest = 0;
      app.discordService.requestDiscordStatus();
    };

    conferir(motivo);
    expect(aviso()).toContain(motivo);

    conferir(null);
    expect(aviso()).toBe('');
  });

  it('os três botões têm a mesma largura e a ajuda pede o id do canal', () => {
    const { fixture, app } = abrir();
    spyOn(app, 'isSpecialUser').and.returnValue(true);
    app.setCurrentView('settings');
    fixture.detectChanges();

    const tela = fixture.nativeElement as HTMLElement;
    const larguras = [...tela.querySelectorAll('button')]
      .filter((b) => /Configurar (Discord Bot|Canal|Guild ID)/.test(b.textContent ?? ''))
      .map((b) => b.offsetWidth);

    expect(larguras.length).toBe(3);
    expect(larguras[0]).toBeGreaterThan(0);
    expect(new Set(larguras).size).withContext(larguras.join(' ')).toBe(1);
    expect(tela.textContent).toContain('ID do canal de voz');
    expect(tela.textContent).not.toContain('Nome do canal de voz');
  });
});
