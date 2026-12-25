import { Component, input, output } from '@angular/core';

/** Aviso de "sua vez" nas janelas abertas por cima da escolha (E236, E317). */
@Component({
  selector: 'app-turn-bar',
  standalone: true,
  template: `
    <div class="turn-bar">
      <span><span role="status">⏰ Sua vez</span>: {{ time() }}s</span>
      <button type="button" (click)="back.emit()">Voltar para a escolha</button>
    </div>
  `,
  styleUrls: ['./draft-turn-bar.scss'],
})
export class DraftTurnBarComponent {
  time = input(0);
  back = output<void>();
}
