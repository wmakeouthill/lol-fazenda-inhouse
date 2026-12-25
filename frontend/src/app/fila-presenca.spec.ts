import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { NEVER, of, Subject, throwError } from 'rxjs';
import { App } from './app';
import { LaneSelectorComponent } from './components/lane-selector/lane-selector';
import { QueueComponent } from './components/queue/queue';
import { ApiService } from './services/api';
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

  it('E318: o botão desligado diz o que falta, sem precisar passar o mouse', () => {
    const lista = spyOn(TestBed.inject(DiscordIntegrationService), 'getDiscordUsersOnline');
    const falta = (linhas: any[], preferencias: any, conectado = true) => {
      lista.and.returnValue(linhas);
      const fixture = TestBed.createComponent(LaneSelectorComponent);
      fixture.componentRef.setInput('currentSummonerName', 'Ana#BR1');
      fixture.componentRef.setInput('discordConnected', conectado);
      fixture.componentRef.setInput('currentPreferences', preferencias);
      fixture.componentRef.setInput('isVisible', true);
      fixture.detectChanges();
      const botao = fixture.nativeElement.querySelector('.btn-primary') as HTMLButtonElement;
      const aviso = (fixture.nativeElement.querySelector('.warning-text')?.textContent ?? '').trim();
      expect(botao.disabled).toBeTrue();
      expect(botao.title).toBe(aviso);
      fixture.destroy();
      return aviso;
    };
    const nada = { primaryLane: '', secondaryLane: '' };

    expect(falta([linha('Ana', true)], nada)).toBe('Escolha a lane primária e a secundária.');
    expect(falta([linha('Ana', true, false)], nada)).toContain('não está vinculada');
    expect(falta([linha('Ana', false)], nada)).toContain('não está no canal');
    expect(falta([], nada, false)).toContain('Discord desconectado');
  });

  it('E318: o cartão manda clicar em Vincular, sem dizer que o vínculo é automático', () => {
    const { texto } = cartao([], true);

    expect(texto()).toContain('clique em Vincular na sua linha');
    expect(texto()).not.toContain('identifica automaticamente sua vinculação');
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

  // Saída da fila que a tela não pediu (E332, E341, E343)
  describe('vaga perdida', () => {
    let app: any;
    let fixture: any;
    let aviso: jasmine.Spy;
    let servidor: ApiService;
    let situacao: { status: string; error?: string };
    let partida: any;

    beforeEach(() => {
      fixture = TestBed.createComponent(App);
      app = fixture.componentInstance as any;
      app.currentPlayer = eu;
      aviso = spyOn(app, 'addNotification');
      servidor = TestBed.inject(ApiService);
      situacao = { status: 'in_queue' };
      partida = null;
      spyOn(servidor, 'checkSyncStatus').and.callFake(() => of(situacao));
      spyOn(servidor, 'getMyActiveMatch').and.callFake(() => of(partida));
      spyOn(servidor, 'getQueueStatus').and.returnValue(NEVER);
    });

    afterEach(() => {
      sessionStorage.removeItem('trocandoConta'); // a troca de conta marca o navegador
      fixture.destroy();
    });

    const consulta = async (status: string, error?: string) => {
      situacao = { status, error };
      app.lastBackendAction = 0;
      await app.checkSyncStatus();
    };
    const empurra = async (removed: any[]) => {
      (TestBed.inject(ElectronEventsService) as any).queueUpdate.set({ data: [], removed });
      await new Promise((resolver) => setTimeout(resolver));
    };
    const perdi = ['warning', 'Você não está mais na fila',
      'O mais provável: 60 segundos fora do canal de voz do Discord, ou conta sem vínculo.'];

    it('E332: o aviso tira a tela da fila na hora, e uma resposta atrasada não devolve', async () => {
      const atrasada = new Subject<any>();
      (servidor.getQueueStatus as jasmine.Spy).and.returnValue(atrasada);
      app._isInQueueSignal.set(true);
      app.refreshQueueStatus();

      await empurra([{ summonerName: 'Ana#BR1', reason: 'left_channel' }]);
      expect(app._isInQueueSignal()).toBeFalse();
      atrasada.next({ isCurrentPlayerInQueue: true, playersInQueue: 1, playersInQueueList: [] });

      expect(app._isInQueueSignal()).toBeFalse();
      expect(app.queueMembershipKnown()).toBeTrue();
    });

    for (const [motivo, texto] of [
      ['admin_clear', 'Um administrador limpou a fila.'],
      ['stale', 'Você passou mais de 2 horas na fila.'],
    ]) {
      it(`E343: saída por ${motivo} tem texto próprio`, async () => {
        await empurra([{ summonerName: 'Ana#BR1', reason: motivo }]);

        expect(aviso).toHaveBeenCalledOnceWith('warning', 'Você saiu da fila', texto);
      });
    }

    it('E341: estava na fila, caiu e voltou fora dela: avisa uma vez', async () => {
      await consulta('in_queue');
      await consulta('none');
      await consulta('none');

      expect(aviso).toHaveBeenCalledOnceWith(...perdi);
      expect(app._isInQueueSignal()).toBeFalse();
    });

    it('E341: a vaga confirmada pelo estado da fila também vale', async () => {
      (servidor.getQueueStatus as jasmine.Spy).and.returnValue(
        of({ isCurrentPlayerInQueue: true, playersInQueue: 1, playersInQueueList: [] }),
      );
      app.refreshQueueStatus();
      (servidor.getQueueStatus as jasmine.Spy).and.returnValue(
        of({ isCurrentPlayerInQueue: false, playersInQueue: 0, playersInQueueList: [] }),
      );
      app.refreshQueueStatus();

      await consulta('none');

      expect(aviso).toHaveBeenCalledOnceWith(...perdi);
    });

    it('E341: resposta com erro não é resposta', async () => {
      await consulta('in_queue');
      await consulta('none', 'banco fora');

      expect(aviso).not.toHaveBeenCalled();
    });

    it('E341: não aparece quando ele mesmo saiu, nem com a saída ainda no ar', async () => {
      await consulta('in_queue');
      const saida = new Subject<any>();
      spyOn(servidor, 'leaveQueue').and.returnValue(saida);
      const saindo = app.leaveQueue();
      await consulta('none');
      saida.next({});
      saida.complete();
      await saindo;
      await consulta('none');

      expect(aviso.calls.allArgs().map((a) => a[1])).toEqual(['Saiu da Fila']);
    });

    it('E341: não aparece quando virou partida', async () => {
      await consulta('in_queue');
      partida = { matchId: 7, status: 'match_found' };
      await consulta('none'); // a sessão ainda não está na partida, mas o nome está
      app.inDraftPhase = true;
      app.ngDoCheck();
      app.inDraftPhase = false;
      partida = null;
      await consulta('none');

      expect(aviso.calls.allArgs().map((a) => a[1])).not.toContain(perdi[1]);
    });

    it('E341: não aparece na troca de conta', async () => {
      await consulta('in_queue');
      spyOn(app, 'reloadApp');
      app.showAccount({ summonerName: 'Bia#BR1', situacao: 'confirmando' });
      await consulta('none');

      expect(aviso.calls.allArgs().map((a) => a[1])).not.toContain(perdi[1]);
    });

    it('E341: não aparece quando o aviso da saída já apareceu, em qualquer ordem', async () => {
      await consulta('in_queue');
      await empurra([{ summonerName: 'Ana#BR1', reason: 'left_channel' }]);
      await consulta('none');
      expect(aviso).toHaveBeenCalledTimes(1);

      aviso.calls.reset();
      await consulta('in_queue');
      await consulta('none');
      await empurra([{ summonerName: 'Ana#BR1', reason: 'left_channel' }]);
      expect(aviso).toHaveBeenCalledOnceWith(...perdi);
    });

    it('E341: não aparece ao abrir o app', async () => {
      await consulta('none');

      expect(aviso).not.toHaveBeenCalled();
    });

    // o servidor não tem canal em tempo real para o navegador: só a consulta pode avisar
    it('E361: no navegador, sem o app, a consulta começa e a saída da fila avisa uma vez', async () => {
      (App.prototype as any).initializeAppSequence.and.callThrough();
      spyOn(servidor, 'checkHealth').and.returnValue(of({} as any));
      spyOn(servidor, 'onWebSocketReady').and.returnValue(throwError(() => new Error('Timeout')));
      for (const alheio of ['setupDiscordStatusListener', 'startLCUStatusCheck',
        'loadConfigFromDatabase', 'startPeriodicUpdates']) spyOn(app, alheio);
      const micro = async () => { for (let i = 0; i < 20; i++) await null; };
      const passa = async (status: string) => {
        situacao = { status };
        app.lastBackendAction = 0;
        jasmine.clock().tick(app.POLLING_INTERVAL_MS);
        await micro();
      };

      jasmine.clock().install();
      try {
        await app.initializeAppSequence();
        await passa('in_queue');
        await passa('none');
        await passa('none');

        expect(aviso).toHaveBeenCalledOnceWith(...perdi);
      } finally {
        app.stopIntelligentPolling();
        jasmine.clock().uninstall();
      }
    });
  });
});
