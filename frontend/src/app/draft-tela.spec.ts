import { provideHttpClient } from '@angular/common/http';
import { HttpTestingController, provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { App } from './app';
import { DraftanyModalComponent } from './components/draft/draft-champion-modal';
import { DraftConfirmationModalComponent } from './components/draft/draft-confirmation-modal';
import { GameInProgressComponent } from './components/game-in-progress/game-in-progress';
import { ElectronGameActionsService } from './services/electron-game-actions.service';

// Draft, confirmação e partida em andamento na tela (E144, E146, E151, E152, E164, E165)
describe('Draft na tela', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(() => {
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    TestBed.configureTestingModule({ providers: [provideHttpClient(), provideHttpClientTesting()] });
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
    document.querySelectorAll('app-confirm-dialog').forEach((aberto) => aberto.parentElement?.remove());
  });

  const http = () => TestBed.inject(HttpTestingController);
  const assenta = () => new Promise((pronto) => setTimeout(pronto));
  const caixa = () => document.querySelector('.confirm-dialog');
  const botao = (texto: string) =>
    [...document.querySelectorAll<HTMLButtonElement>('.confirm-dialog button')]
      .find((b) => b.textContent?.includes(texto))!;

  it('E144: clique duplo em Confirmar Draft Final manda um pedido só', () => {
    const fixture = TestBed.createComponent(DraftConfirmationModalComponent);
    fixture.componentRef.setInput('session', { id: 7, phases: [], blueTeam: [], redTeam: [] });
    fixture.componentRef.setInput('currentPlayer', { summonerName: 'Ana#BR1' });
    void fixture.componentInstance.confirmFinalDraft();
    void fixture.componentInstance.confirmFinalDraft();
    expect(http().match((r) => r.url.endsWith('/match/7/confirm-final-draft')).length).toBe(1);
    fixture.destroy();
  });

  it('E151: a busca de campeão não liga para acento', () => {
    const fixture = TestBed.createComponent(DraftanyModalComponent);
    const component = fixture.componentInstance;
    component.champions = [{ id: 'Lux', key: '1', name: 'Lux' }, { id: 'Seraphine', key: '2', name: 'Seraphine' }] as any;
    component.session = { phases: [{}], currentAction: 0 } as any;
    for (const [termo, nome] of [['lúx', 'Lux'], ['séraphine', 'Seraphine']]) {
      component.onSearchChange(termo);
      expect(component.filteredChampionsList.map((c) => c.name)).toEqual([nome]);
    }
    fixture.destroy();
  });

  for (const [type, rotulo] of [['ban', 'Confirmar Ban'], ['pick', 'Confirmar Escolha']]) {
    it(`E152: o botão da janela diz "${rotulo}"`, () => {
      const fixture = TestBed.createComponent(DraftanyModalComponent);
      const component = fixture.componentInstance;
      spyOn(component as any, 'loadanys');
      component.isVisible = true;
      component.session = { phases: [{ type, byPlayer: 'Ana#BR1' }], currentAction: 0 } as any;
      fixture.detectChanges();
      const texto = fixture.nativeElement.querySelector('.confirm-btn').textContent.replace(/\s+/g, ' ');
      expect(texto.trim().endsWith(rotulo)).withContext(texto).toBeTrue();
      fixture.destroy();
    });
  }

  it('E164: cancelar o draft pergunta numa janela do app, e Voltar não cancela nada', async () => {
    const nativo = spyOn(window, 'confirm').and.returnValue(true);
    const fixture = TestBed.createComponent(App);
    spyOn(TestBed.inject(ElectronGameActionsService), 'isElectron').and.returnValue(false);
    const app = fixture.componentInstance as any;
    app.draftData = { matchId: 7 };
    const pedidos = () => http().match((r) => r.url.includes('/match/7/cancel') || r.url.endsWith('/match/7'));

    let saida = app.exitDraft();
    await assenta();
    expect(nativo).not.toHaveBeenCalled();
    expect(caixa()?.textContent).toContain('cancelar o draft');
    botao('Voltar').click();
    await saida;
    expect(caixa()).toBeNull();
    expect(pedidos().length).toBe(0);

    saida = app.exitDraft();
    await assenta();
    botao('Cancelar partida').click();
    await assenta();
    const [pedido] = pedidos();
    pedido.flush({ success: true });
    await saida;
  });

  it('E317: a partida encontrada vem para a frente das janelas do app', async () => {
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    app.showAdjustLpModal = app.showChampionshipModal = true;
    let resposta: boolean | undefined;
    void app.confirmation.ask('Vincular?', 'Vincular').then((valor: boolean) => (resposta = valor));

    app.handleMatchFound({ matchId: 7, teams: { blue: { players: [] }, red: { players: [] } } });
    fixture.detectChanges();
    await assenta();

    expect(app.showAdjustLpModal).toBeFalse();
    expect(app.showChampionshipModal).toBeFalse();
    expect(resposta).toBeFalse();
    fixture.destroy();
  });

  it('E164: cancelar a partida em andamento usa a mesma janela', async () => {
    const nativo = spyOn(window, 'confirm').and.returnValue(true);
    const fixture = TestBed.createComponent(GameInProgressComponent);
    fixture.componentRef.setInput('gameData', { matchId: 7 });
    const saida = fixture.componentInstance.cancelGame();
    await assenta();
    expect(nativo).not.toHaveBeenCalled();
    botao('Voltar').click();
    await saida;
    expect(http().match((r) => r.url.includes('/match/7')).length).toBe(0);
    fixture.destroy();
  });

  it('E165: as rotas da partida em andamento aparecem em português', () => {
    const nome = (rota: string) => GameInProgressComponent.prototype.getLaneName.call({}, rota);
    expect(['top', 'jungle', 'mid', 'adc', 'bot', 'support', 'fill'].map(nome))
      .toEqual(['Topo', 'Selva', 'Meio', 'Atirador', 'Atirador', 'Suporte', 'Autofill']);
  });

  it('E146 e P19b: com a rota no servidor, a partida em andamento oferece Espectadores', () => {
    const fixture = TestBed.createComponent(GameInProgressComponent);
    fixture.componentRef.setInput('gameData', { matchId: 7, team1: [], team2: [] });
    fixture.detectChanges();
    expect(fixture.nativeElement.textContent).toContain('Cancelar Partida');
    expect(fixture.nativeElement.textContent).toContain('Espectadores');
    fixture.destroy();
  });
});
