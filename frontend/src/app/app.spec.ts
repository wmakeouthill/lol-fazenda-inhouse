import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { App } from './app';
import { ElectronEventsService } from './services/electron-events.service';

describe('App', () => {
  let onerror: OnErrorEventHandler;
  let onrejection: typeof window.onunhandledrejection;

  beforeEach(async () => {
    // o ngOnInit troca os tratadores globais (que o karma usa) e liga rede e timers
    onerror = window.onerror;
    onrejection = window.onunhandledrejection;
    spyOn(App.prototype as any, 'initializeAppSequence').and.resolveTo();
    await TestBed.configureTestingModule({
      imports: [App],
      providers: [provideHttpClient(), provideHttpClientTesting()],
    }).compileComponents();
  });

  afterEach(() => {
    window.onerror = onerror;
    window.onunhandledrejection = onrejection;
  });

  it('should create the app', () => {
    const fixture = TestBed.createComponent(App);
    expect(fixture.componentInstance).toBeTruthy();
    fixture.destroy();
  });

  it('should render title', () => {
    const fixture = TestBed.createComponent(App);
    fixture.detectChanges();
    const tela = fixture.nativeElement as HTMLElement;
    expect(tela.querySelector('h1')?.textContent).toContain('Fazenda INHOUSE');
    expect(tela.querySelector('app-dashboard')).toBeTruthy();

    const fila = [...tela.querySelectorAll<HTMLButtonElement>('.nav-buttons button')]
      .find((b) => b.textContent!.includes('Fila'))!;
    fila.click();
    fixture.detectChanges();
    expect(tela.querySelector('app-queue')).toBeTruthy();
    expect(tela.querySelector('app-dashboard')).toBeNull();
    expect(fila.classList).toContain('active');
    fixture.destroy();
  });

  it('E69: conta trocada no LoL recarrega o jogador; a mesma conta não', () => {
    const recarrega = spyOn(App.prototype as any, 'loadPlayerData');
    const fixture = TestBed.createComponent(App);
    const app = fixture.componentInstance as any;
    const eventos = TestBed.inject(ElectronEventsService);
    app.currentPlayer = { gameName: 'Antiga', tagLine: 'BR1' };

    eventos.lolAccountChanged.set({ summonerName: 'Antiga#BR1' });
    fixture.detectChanges();
    expect(recarrega).not.toHaveBeenCalled();

    eventos.lolAccountChanged.set({ summonerName: 'Nova#BR1' });
    fixture.detectChanges();
    expect(recarrega).toHaveBeenCalledTimes(1);
    fixture.destroy();
  });

  it('E83: avisa quando a conta já está aberta em outro computador', () => {
    const aviso = spyOn(App.prototype as any, 'addNotification');
    const fixture = TestBed.createComponent(App);

    TestBed.inject(ElectronEventsService).lolAccountConflict.set({
      message: 'Esta conta já está aberta em outro computador.',
    });
    fixture.detectChanges();

    expect(aviso).toHaveBeenCalledWith(
      'warning', 'Conta em uso', 'Esta conta já está aberta em outro computador.'
    );
    fixture.destroy();
  });
});
