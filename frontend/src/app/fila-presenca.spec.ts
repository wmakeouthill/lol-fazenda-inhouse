import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { App } from './app';
import { LaneSelectorComponent } from './components/lane-selector/lane-selector';
import { QueueComponent } from './components/queue/queue';
import { DiscordIntegrationService } from './services/discord-integration.service';
import { ElectronEventsService } from './services/electron-events.service';

// Presença na fila (E237, E238, E239; D3)
describe('Presença na fila', () => {
  const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
  const linha = (nome: string, inChannel: boolean, vinculado = true) => ({
    id: nome, username: nome, displayName: nome, inChannel, hasAppOpen: true,
    linkedNickname: vinculado ? { gameName: nome, tagLine: 'BR1' } : null,
  });
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
    const discord = TestBed.inject(DiscordIntegrationService);
    spyOn(discord, 'checkConnection');
    spyOn(discord, 'requestDiscordUsers');
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  function seletor(linhas: any[], conectado = true) {
    spyOn(TestBed.inject(DiscordIntegrationService), 'getDiscordUsersOnline').and.returnValue(linhas);
    const fixture = TestBed.createComponent(LaneSelectorComponent);
    fixture.componentRef.setInput('currentSummonerName', 'Ana#BR1');
    fixture.componentRef.setInput('discordConnected', conectado);
    fixture.componentRef.setInput('currentPreferences', { primaryLane: 'top', secondaryLane: 'mid' });
    fixture.componentRef.setInput('isVisible', true);
    fixture.detectChanges();
    const aviso = (fixture.nativeElement.querySelector('.warning-message')?.textContent ?? '').replace(/\s+/g, ' ');
    const botao = fixture.nativeElement.querySelector('.btn-primary') as HTMLButtonElement;
    const liberado = !botao.disabled;
    fixture.destroy();
    return { aviso, liberado };
  }

  it('E237: sem vínculo, o motivo é a falta de vínculo, mesmo no canal', () => {
    const { aviso, liberado } = seletor([linha('Ana', true, false)]);

    expect(aviso).toContain('não está vinculada');
    expect(liberado).toBeFalse();
  });

  it('E178: vinculada e fora do canal não entra; no canal entra', () => {
    const fora = seletor([linha('Ana', false)]);
    expect(fora.aviso).toContain('não está no canal monitorado');
    expect(fora.liberado).toBeFalse();
  });

  it('E178: vinculada e no canal pode entrar', () => {
    const { aviso, liberado } = seletor([linha('Ana', true)]);

    expect(aviso.trim()).toBe('');
    expect(liberado).toBeTrue();
  });

  function cartao(linhas: any[], conectado: boolean) {
    const fixture = TestBed.createComponent(QueueComponent);
    fixture.componentRef.setInput('currentPlayer', eu);
    const fila = fixture.componentInstance as any;
    fixture.detectChanges();
    fila.isDiscordConnected.set(conectado);
    fila.discordUsersOnline.set(linhas);
    fixture.detectChanges();
    const texto = () => fixture.nativeElement.textContent.replace(/\s+/g, ' ') as string;
    return { fixture, texto };
  }

  it('E239: com o bot fora, o botão desligado diz que a entrada volta com o Discord', () => {
    const { fixture, texto } = cartao([], false);

    expect((fixture.nativeElement.querySelector('.join-btn') as HTMLButtonElement).disabled).toBeTrue();
    expect(texto()).toContain('A entrada volta quando o Discord voltar');
    fixture.destroy();
  });

  it('E238: quem saiu do canal não conta como presente na lista', () => {
    const { fixture, texto } = cartao([linha('Ana', true), linha('Bia', true), linha('Caio', false)], true);

    expect(texto()).toContain('Lobby Discord (2)');
    expect(texto()).toContain('Usuários Online: 2');
    const caio = [...fixture.nativeElement.querySelectorAll('.table-row')]
      .find((r: any) => r.textContent.includes('Caio')) as HTMLElement;
    expect(caio.querySelector('.col-status')!.textContent).toContain('Fora do canal');
    fixture.destroy();
  });

  it('E238: com o bot fora, ninguém é contado nem dado como fora do canal', () => {
    const { fixture, texto } = cartao([linha('Ana', false)], false);

    expect(texto()).toContain('Lobby Discord (0)');
    expect(texto()).toContain('Sem Discord');
    fixture.destroy();
  });

  it('D3: quem é tirado da fila recebe o aviso; os outros não', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.currentPlayer = eu;
    const aviso = spyOn(app, 'addNotification');
    const eventos = TestBed.inject(ElectronEventsService) as any;
    const chega = async (removed: any[]) => {
      eventos.queueUpdate.set({ data: [], removed });
      await new Promise((resolver) => setTimeout(resolver));
    };

    await chega([{ summonerName: 'Bia#BR1', reason: 'left_channel' }]);
    expect(aviso).not.toHaveBeenCalled();

    await chega([{ summonerName: 'ana#br1', reason: 'left_channel' }]);
    expect(aviso).toHaveBeenCalledOnceWith(
      'warning', 'Você saiu da fila', 'Você ficou 60 segundos fora do canal de voz do Discord.'
    );
    fixture.destroy();
  });
});
