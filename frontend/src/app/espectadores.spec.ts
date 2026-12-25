import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { GameInProgressComponent } from './components/game-in-progress/game-in-progress';
import { SpectatorsModalComponent } from './components/spectators-modal/spectators-modal.component';

// Mutar espectadores (docs/specs/mutar-espectadores.md, "O que a janela atual ainda precisa")
describe('Espectadores', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;
  const espectador = (isMuted: boolean) => ({
    discordId: '7', discordUsername: 'Plateia', channelName: '🔵 Time Azul #7', isMuted,
  });

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    await TestBed.configureTestingModule({
      imports: [SpectatorsModalComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  const http = () => TestBed.inject(HttpTestingController);

  function janela() {
    const fixture = TestBed.createComponent(SpectatorsModalComponent);
    fixture.componentRef.setInput('matchId', 7);
    fixture.componentRef.setInput('summonerName', 'Ana#BR1');
    fixture.detectChanges();
    const responder = (lista = [espectador(false)]) => {
      http().expectOne((r) => r.url.endsWith('/discord/match/7/spectators'))
        .flush({ success: true, spectators: lista, count: lista.length });
      fixture.detectChanges();
    };
    const tela = fixture.nativeElement as HTMLElement;
    const botao = () => tela.querySelector('.mute-btn') as HTMLButtonElement;
    return { fixture, tela, botao, responder };
  }

  it('o Time Azul sai azul', () => {
    const { fixture, tela, responder } = janela();
    responder();

    expect(tela.querySelector('.channel-badge')!.classList).toContain('badge-blue');
    fixture.destroy();
  });

  it('enquanto envia, o botão diz e trava', () => {
    const { fixture, botao, responder } = janela();
    responder();

    botao().click();
    fixture.detectChanges();

    expect(botao().disabled).toBeTrue();
    expect(botao().textContent).toContain('Enviando');
    http().expectOne((r) => r.url.endsWith('/spectator/7/mute')).flush({ success: true, message: 'ok' });
    fixture.detectChanges();
    expect(botao().disabled).toBeFalse();
    expect(botao().textContent).toContain('Desmutar');
    fixture.destroy();
  });

  it('a recusa mostra o motivo do servidor e a lista continua', () => {
    const { fixture, tela, botao, responder } = janela();
    responder();

    botao().click();
    http().expectOne((r) => r.url.endsWith('/spectator/7/mute'))
      .flush({ detail: 'Não dá para calar o dono do servidor.' }, { status: 409, statusText: 'Conflict' });
    fixture.detectChanges();

    expect(tela.textContent).toContain('Não dá para calar o dono do servidor.');
    expect(tela.textContent).toContain('Plateia');
    fixture.destroy();
  });

  it('Esc fecha a janela', () => {
    const { fixture, responder } = janela();
    responder([]);
    const fechou = jasmine.createSpy('fechou');
    fixture.componentInstance.closed.subscribe(fechou);

    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));

    expect(fechou).toHaveBeenCalled();
    fixture.destroy();
  });

  it('o rodapé não tem caractere quebrado e a lista se atualiza sozinha', () => {
    jasmine.clock().install();
    try {
      const { fixture, tela, responder } = janela();
      responder();

      jasmine.clock().tick(5000);
      responder([espectador(true)]);

      expect(tela.textContent).not.toContain('\uFFFD');
      expect(tela.querySelector('.mute-btn')!.textContent).toContain('Desmutar');
      fixture.destroy();
      jasmine.clock().tick(5000);
      http().expectNone((r) => r.url.endsWith('/spectators'));
    } finally {
      jasmine.clock().uninstall();
    }
  });

  it('o botão Espectadores está na partida em andamento', () => {
    const jogo = TestBed.createComponent(GameInProgressComponent);
    jogo.componentRef.setInput('gameData', { matchId: 7, team1: [], team2: [] });
    jogo.detectChanges();
    expect(jogo.nativeElement.textContent).toContain('Espectadores');
    jogo.destroy();
  });
});
