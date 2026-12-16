"""Макеты для испытаний. Ни одного исходника газеты в тестах."""
import fitz


def make_issue(path, signature='Курсант Сергей САВЕНКО', title='Мост через реку',
               continuation=False, photo=True, scan=False, header=True,
               neighbor='Иван ПРИМЕР', number=41):
    """Два независимых материала и цветные контрольные изображения."""
    with fitz.open() as doc:
        for index in range(1 + int(continuation)):
            page = doc.new_page(width=600, height=800)
            for name, font in [('Book', 'helv'), ('Heavy', 'hebo')]:
                page.insert_font(fontname=name, fontbuffer=fitz.Font(font).buffer)

            def line(x, y, text, size=11, bold=False):
                page.insert_text((x, y), text, fontsize=size,
                                 fontname='Heavy' if bold else 'Book')

            def swatch(x, color):
                pix = fitz.Pixmap(fitz.csRGB, 500, 300, bytes(color) * 150_000, False)
                page.insert_image((x, 110, x+250, 260), stream=pix.tobytes('png'))

            if scan:
                swatch(30, (0, 0, 255))
                continue

            if header:
                line(20, 25, str(index+1), 15, True)
                line(60, 25, 'ГОРОДСКАЯ ХРОНИКА', 14, True)
                line(405, 25, f'9 марта 2030 года № {number}', 13)
            page.draw_line((20, 38), (580, 38))
            page.draw_line((300, 58), (300, 743))
            line(20, 65, 'РЕПОРТАЖ', 11, True)
            line(20, 94, title, 23, True)
            if photo:
                swatch(20, (0, 255, 0))
            if index:
                line(20, 282, 'Начало на с. 1')
            text = [
                'На рассвете открыли новый мост.' if not index else 'Вечером зажглись фонари.',
                'Рядом с ним разбили сад и в апре-',
                'ле посадили молодые деревья.',
                'Кто-то вернулся к реке, а остальные',
                'отправились дальше по берегу.',
            ]
            for n, value in enumerate(text):
                line(20, 312 + n*14, value)
            if continuation and not index:
                line(20, 430, 'Продолжение на с. 2', 10)
            elif signature:
                for n, part in enumerate(signature.split('\n')):
                    line(20, 430 + n*13, part, 10, True)

            line(325, 94, 'Соседняя заметка', 21, True)
            swatch(325, (255, 0, 0))
            line(325, 312, 'Другая редакция собирает материалы.')
            line(325, 326, 'Метка PRIVATE_CANARY_X91.')
            line(325, 430, neighbor, 10, True)
        doc.save(path)
    return path
