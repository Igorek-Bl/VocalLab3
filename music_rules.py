"""
Правила фоновой музыки (без Qt, чтобы их можно было проверить тестами).

Музыка ДОЛЖНА молчать, когда:
  - окно приложения свёрнуто (после разворачивания она продолжится);
  - идёт упражнение (нажали «Старт»; пока оно не остановлено или не закончилось, в т.ч. на паузе);
  - играет караоке - минусовка или видео (в том числе в тот момент, когда видео сняли с паузы);
  - караоке открыто на весь экран - даже если видео стоит на паузе;
  - открыт «Мой диапазон» или в «Настройках» идёт проверка микрофона: микрофон не должен слышать музыку.
В остальных случаях (главный экран, профиль, каталог, статистика, тренировка до старта) музыка играет.
"""


def music_blocked(page, training_state, karaoke_playing, karaoke_fullscreen,
                  mic_testing=False, minimized=False):
    if minimized:
        return True
    if page == "range":
        return True
    if page == "settings" and mic_testing:
        return True
    if page == "training" and training_state != "idle":
        return True
    if page == "catalog" and (karaoke_playing or karaoke_fullscreen):
        return True
    return False
