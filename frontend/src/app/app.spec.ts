import { provideHttpClient } from '@angular/common/http';
import { provideHttpClientTesting } from '@angular/common/http/testing';
import { TestBed } from '@angular/core/testing';
import { App } from './app';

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
});
