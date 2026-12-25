import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of } from 'rxjs';
import { ConfirmService } from './components/confirm-dialog/confirm-dialog';
import { QueueComponent } from './components/queue/queue';
import { ApiService } from './services/api';
import { DiscordIntegrationService } from './services/discord-integration.service';

// Vínculo pelo app (E234, E256, E190)
describe('Vincular na fila', () => {
  const eu = { id: 1, gameName: 'Ana', tagLine: 'BR1', displayName: 'Ana#BR1', summonerName: 'Ana#BR1' };
  const linhas = [
    { id: '111', username: 'ana_dc', displayName: 'Aninha do servidor', linkedNickname: null },
    { id: '222', username: 'bia_dc', displayName: 'Bia', linkedNickname: null },
  ];
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(async () => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    await TestBed.configureTestingModule({
      imports: [QueueComponent],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
    const discord = TestBed.inject(DiscordIntegrationService);
    spyOn(discord, 'checkConnection');
    spyOn(discord, 'requestDiscordUsers');
  });

  afterEach(() => {
    delete (window as any).electronAPI;
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  /** O Discord aberto neste PC é o da Ana. */
  function noApp(): void {
    (window as any).electronAPI = {
      discordLocalUser: async () => ({ success: true, id: '111', username: 'ana_dc' }),
    };
  }

  // whenStable não volta: a tela da fila tem relógios rodando
  const escoar = () => new Promise((resolver) => setTimeout(resolver));

  async function abrir() {
    const fixture = TestBed.createComponent(QueueComponent);
    fixture.componentRef.setInput('currentPlayer', eu);
    const fila = fixture.componentInstance as any;
    fixture.detectChanges();
    fila.discordUsersOnline.set(linhas);
    await escoar();
    fixture.detectChanges();
    const botoes = () => [...fixture.nativeElement.querySelectorAll('.link-btn')] as HTMLButtonElement[];
    return { fixture, fila, botoes };
  }

  it('o botão aparece só na linha do Discord aberto neste PC', async () => {
    noApp();
    const { fixture, botoes } = await abrir();

    expect(botoes().length).toBe(1);
    expect(botoes()[0].closest('.table-row')!.textContent).toContain('Aninha do servidor');
    fixture.destroy();
  });

  it('no navegador, sem saber qual é o Discord deste PC, não há botão', async () => {
    const { fixture, botoes } = await abrir();

    expect(botoes().length).toBe(0);
    fixture.destroy();
  });

  it('pergunta antes e manda o usuário do Discord, não o nome de exibição', async () => {
    noApp();
    const { fixture, botoes } = await abrir();
    const perguntar = spyOn(TestBed.inject(ConfirmService), 'ask').and.resolveTo(false);
    const enviar = spyOn(TestBed.inject(ApiService), 'postDiscordAutoLink').and.returnValue(of({}));

    botoes()[0].click();
    await escoar();
    expect(perguntar.calls.mostRecent().args[0]).toContain('Ana#BR1');
    expect(enviar).not.toHaveBeenCalled();

    perguntar.and.resolveTo(true);
    botoes()[0].click();
    await escoar();
    expect(enviar).toHaveBeenCalledOnceWith('111', 'ana_dc', 'Ana#BR1');
    fixture.destroy();
  });
});
