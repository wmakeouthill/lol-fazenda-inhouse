import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { of, Subject } from 'rxjs';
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

  // O Discord deste PC pode ser trocado ou fechado com a fila aberta (E323)
  const ana = { success: true, id: '111', username: 'ana_dc' };
  const bia = { success: true, id: '222', username: 'bia_dc' };
  const listaNova = () => (TestBed.inject(DiscordIntegrationService) as any).usersSubject.next([...linhas]);
  const linhaDoBotao = (botoes: () => HTMLButtonElement[]) => botoes()[0]?.closest('.table-row')!.textContent;

  /** Relógio de mentira: o prazo da releitura pela lista anda quando o teste manda. */
  function relogio(): () => void {
    let agora = Date.now();
    spyOn(Date, 'now').and.callFake(() => agora);
    return () => (agora += 30_000);
  }

  async function comConta(conta: () => object) {
    const ler = jasmine.createSpy('discordLocalUser').and.callFake(async () => conta());
    (window as any).electronAPI = { discordLocalUser: ler };
    const tela = await abrir();
    const chegaLista = async () => {
      listaNova();
      await escoar();
      tela.fixture.detectChanges();
    };
    return { ...tela, ler, chegaLista };
  }

  it('E323: dez listas em sequência geram uma leitura só', async () => {
    relogio();
    const { fixture, ler, chegaLista } = await comConta(() => ana);

    for (let i = 0; i < 10; i++) await chegaLista();

    expect(ler).toHaveBeenCalledTimes(1);
    fixture.destroy();
  });

  it('E323: a troca de conta aparece na leitura seguinte; Discord fechado, o botão some', async () => {
    const passar = relogio();
    let conta: object = ana;
    const { fixture, botoes, chegaLista } = await comConta(() => conta);

    conta = bia;
    passar();
    await chegaLista();
    expect(botoes().length).toBe(1);
    expect(linhaDoBotao(botoes)).toContain('Bia');

    conta = { success: false, closed: true };
    passar();
    await chegaLista();
    expect(botoes().length).toBe(0);
    fixture.destroy();
  });

  it('E323: app antigo, que não diz se está fechado, conta como fechado', async () => {
    const passar = relogio();
    let conta: object = ana;
    const { fixture, botoes, chegaLista } = await comConta(() => conta);

    conta = { success: false };
    passar();
    await chegaLista();

    expect(botoes().length).toBe(0);
    fixture.destroy();
  });

  it('E323: recusa não apaga o botão, e o clique sem leitura boa avisa e não vincula', async () => {
    const passar = relogio();
    let conta: object = ana;
    const { fixture, botoes, chegaLista } = await comConta(() => conta);
    const perguntar = spyOn(TestBed.inject(ConfirmService), 'ask').and.resolveTo(true);
    const avisar = spyOn(TestBed.inject(ConfirmService), 'tell').and.resolveTo(true);
    const enviar = spyOn(TestBed.inject(ApiService), 'postDiscordAutoLink').and.returnValue(of({}));

    conta = { success: false, closed: false };
    passar();
    await chegaLista();
    expect(botoes().length).toBe(1);

    botoes()[0].click();
    await escoar();
    fixture.detectChanges();

    expect(avisar).toHaveBeenCalledOnceWith('Não deu para conferir o Discord deste PC. Tente de novo em instantes.');
    expect(perguntar).not.toHaveBeenCalled();
    expect(enviar).not.toHaveBeenCalled();
    expect(botoes().length).toBe(1);
    fixture.destroy();
  });

  it('E323: trocou entre a lista e o clique: atualiza a lista e não vincula', async () => {
    let conta: object = ana;
    (window as any).electronAPI = { discordLocalUser: async () => conta };
    const { fixture, botoes } = await abrir();
    const perguntar = spyOn(TestBed.inject(ConfirmService), 'ask').and.resolveTo(true);
    const enviar = spyOn(TestBed.inject(ApiService), 'postDiscordAutoLink').and.returnValue(of({}));
    const pedirLista = TestBed.inject(DiscordIntegrationService).requestDiscordUsers as jasmine.Spy;
    pedirLista.calls.reset();

    conta = bia;
    botoes()[0].click();
    await escoar();
    fixture.detectChanges();

    expect(perguntar).not.toHaveBeenCalled();
    expect(enviar).not.toHaveBeenCalled();
    expect(pedirLista).toHaveBeenCalled();
    expect(linhaDoBotao(botoes)).toContain('Bia');
    fixture.destroy();
  });

  it('E323: uma leitura por vez, e a do clique começa depois da que já estava no ar', async () => {
    const abertas: ((resposta: object) => void)[] = [];
    (window as any).electronAPI = { discordLocalUser: () => new Promise((ok) => abertas.push(ok)) };
    const passar = relogio();
    const { fixture, botoes } = await abrir();
    const enviar = spyOn(TestBed.inject(ApiService), 'postDiscordAutoLink').and.returnValue(of({}));
    spyOn(TestBed.inject(ConfirmService), 'ask').and.resolveTo(true);
    expect(abertas.length).toBe(1);
    abertas[0](ana);
    await escoar();
    fixture.detectChanges();

    passar();
    listaNova();
    passar();
    listaNova();
    expect(abertas.length).withContext('uma por vez').toBe(2);
    botoes()[0].click(); // com a leitura da lista ainda no ar
    await escoar();
    expect(abertas.length).toBe(2);
    abertas[1](ana); // resposta de antes da troca
    await escoar();
    expect(abertas.length).toBe(3);
    expect(enviar).not.toHaveBeenCalled();
    abertas[2](bia);
    await escoar();

    expect(enviar).not.toHaveBeenCalled();
    fixture.destroy();
  });

  it('E323: dois cliques enquanto o Discord é relido fazem uma pergunta só', async () => {
    noApp();
    const { fixture, botoes } = await abrir();
    const perguntar = spyOn(TestBed.inject(ConfirmService), 'ask').and.resolveTo(false);

    botoes()[0].click();
    botoes()[0].click();
    await escoar();

    expect(perguntar).toHaveBeenCalledTimes(1);
    fixture.destroy();
  });

  it('E325: o nome sem tag entra na lista como veio', async () => {
    noApp();
    const { fixture, fila, botoes } = await abrir();
    fixture.componentRef.setInput('currentPlayer', { ...eu, displayName: 'Ana', summonerName: 'Ana' });
    fixture.detectChanges();
    spyOn(TestBed.inject(ConfirmService), 'ask').and.resolveTo(true);
    spyOn(TestBed.inject(ApiService), 'postDiscordAutoLink').and.returnValue(new Subject<any>());

    botoes()[0].click();
    await escoar();

    const linha = fila.discordUsersOnline().find((u: any) => u.id === '111');
    expect(fila.getLinkedNickname(linha)).toBe('Ana');
    fixture.destroy();
  });
});
