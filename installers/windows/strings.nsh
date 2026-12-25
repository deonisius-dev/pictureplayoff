; What the Windows installer says, in the game's languages. TEXT takes a text's name and its words in English, Spanish,
; French, German, Russian and Chinese (simplified): one left out stops the build. $\r$\n is a new line.
; The words for what's on the screen (Next, Browse, private networks) are the ones Windows itself uses.

!macro TEXT name en es fr de ru zh
  LangString ${name} ${LANG_ENGLISH} "${en}"
  LangString ${name} ${LANG_SPANISH} "${es}"
  LangString ${name} ${LANG_FRENCH} "${fr}"
  LangString ${name} ${LANG_GERMAN} "${de}"
  LangString ${name} ${LANG_RUSSIAN} "${ru}"
  LangString ${name} ${LANG_SIMPCHINESE} "${zh}"
!macroend

; ------------------------------------------------------------- the first page
!insertmacro TEXT WelcomeNew \
  "This installs PicturePlayoff ${VERSION}, the picture party game. It brings everything it needs.$\r$\n$\r$\nYou choose who it's for, and which folder or drive it goes to.$\r$\n$\r$\nClick Next to continue." \
  "Se va a instalar PicturePlayoff ${VERSION}, el juego de imágenes para fiestas. Trae todo lo que necesita.$\r$\n$\r$\nTú eliges para quién es y en qué carpeta o unidad se instala.$\r$\n$\r$\nHaz clic en Siguiente para continuar." \
  "Ce programme installe PicturePlayoff ${VERSION}, le jeu de soirée en images, avec tout ce qu’il lui faut.$\r$\n$\r$\nVous choisissez pour qui il est installé, et dans quel dossier ou sur quel disque.$\r$\n$\r$\nCliquez sur Suivant pour continuer." \
  "Hiermit wird PicturePlayoff ${VERSION} installiert, das Bilder-Partyspiel. Es bringt alles mit, was es braucht.$\r$\n$\r$\nDu entscheidest, für wen es ist und in welchen Ordner oder auf welches Laufwerk es kommt.$\r$\n$\r$\nKlicke auf „Weiter“, um fortzufahren." \
  "Этот мастер установит PicturePlayoff ${VERSION} — игру в картинки для компании. Всё нужное уже внутри.$\r$\n$\r$\nВы сами выберете, для кого она и в какую папку или на какой диск её установить.$\r$\n$\r$\nНажмите «Далее», чтобы продолжить." \
  "即将安装画画派对游戏 PicturePlayoff ${VERSION}，所需的一切都已包含在内。$\r$\n$\r$\n你可以选择为谁安装，以及装到哪个文件夹或磁盘。$\r$\n$\r$\n点击“下一步”继续。"

!insertmacro TEXT WelcomeUpdate \
  "PicturePlayoff $InstalledVersion is installed on this computer. This updates it to ${VERSION}.$\r$\n$\r$\nYour games, people and settings stay. If PicturePlayoff is running, it's closed first.$\r$\n$\r$\nClick Next to continue." \
  "PicturePlayoff $InstalledVersion está instalado en esta computadora. Se va a actualizar a la versión ${VERSION}.$\r$\n$\r$\nTus partidas, personas y ajustes se conservan. Si PicturePlayoff está en marcha, antes se cierra.$\r$\n$\r$\nHaz clic en Siguiente para continuar." \
  "PicturePlayoff $InstalledVersion est installé sur cet ordinateur. Ce programme le met à jour vers la version ${VERSION}.$\r$\n$\r$\nVos parties, personnes et paramètres sont conservés. Si PicturePlayoff est lancé, il est d’abord fermé.$\r$\n$\r$\nCliquez sur Suivant pour continuer." \
  "PicturePlayoff $InstalledVersion ist auf diesem Computer installiert und wird jetzt auf ${VERSION} aktualisiert.$\r$\n$\r$\nDeine Spiele, Personen und Einstellungen bleiben erhalten. Falls PicturePlayoff läuft, wird es vorher geschlossen.$\r$\n$\r$\nKlicke auf „Weiter“, um fortzufahren." \
  "На этом компьютере установлен PicturePlayoff $InstalledVersion. Он обновится до версии ${VERSION}.$\r$\n$\r$\nВаши игры, люди и настройки сохранятся. Если PicturePlayoff запущен, сначала он закроется.$\r$\n$\r$\nНажмите «Далее», чтобы продолжить." \
  "这台电脑上已安装 PicturePlayoff $InstalledVersion，现在将它更新到 ${VERSION}。$\r$\n$\r$\n你的游戏、人物和设置都会保留。如果 PicturePlayoff 正在运行，会先将它关闭。$\r$\n$\r$\n点击“下一步”继续。"

!insertmacro TEXT WelcomeAgain \
  "PicturePlayoff ${VERSION} is installed on this computer already. This installs it again, which repairs a copy that doesn't start.$\r$\n$\r$\nYour games, people and settings stay.$\r$\n$\r$\nClick Next to continue." \
  "PicturePlayoff ${VERSION} ya está instalado en esta computadora. Se va a instalar otra vez, lo que repara una copia que no arranca.$\r$\n$\r$\nTus partidas, personas y ajustes se conservan.$\r$\n$\r$\nHaz clic en Siguiente para continuar." \
  "PicturePlayoff ${VERSION} est déjà installé sur cet ordinateur. Ce programme l’installe à nouveau, ce qui répare une copie qui ne démarre pas.$\r$\n$\r$\nVos parties, personnes et paramètres sont conservés.$\r$\n$\r$\nCliquez sur Suivant pour continuer." \
  "PicturePlayoff ${VERSION} ist auf diesem Computer schon installiert. Es wird noch einmal installiert: Das repariert eine Kopie, die nicht startet.$\r$\n$\r$\nDeine Spiele, Personen und Einstellungen bleiben erhalten.$\r$\n$\r$\nKlicke auf „Weiter“, um fortzufahren." \
  "PicturePlayoff ${VERSION} уже установлен на этом компьютере. Он установится заново: это поможет, если игра не запускается.$\r$\n$\r$\nВаши игры, люди и настройки сохранятся.$\r$\n$\r$\nНажмите «Далее», чтобы продолжить." \
  "这台电脑上已安装 PicturePlayoff ${VERSION}。现在重新安装一次，可以修复无法启动的问题。$\r$\n$\r$\n你的游戏、人物和设置都会保留。$\r$\n$\r$\n点击“下一步”继续。"

!insertmacro TEXT WelcomeOlder \
  "A newer PicturePlayoff ($InstalledVersion) is installed on this computer. This puts the older ${VERSION} in its place.$\r$\n$\r$\nYour games, people and settings stay, but an older version may not understand everything a newer one saved.$\r$\n$\r$\nClick Next to go back to ${VERSION}, or Cancel to keep $InstalledVersion." \
  "En esta computadora hay instalado un PicturePlayoff más nuevo ($InstalledVersion). En su lugar se va a instalar la versión anterior ${VERSION}.$\r$\n$\r$\nTus partidas, personas y ajustes se conservan, pero una versión anterior quizá no entienda todo lo que guardó una más nueva.$\r$\n$\r$\nHaz clic en Siguiente para volver a ${VERSION}, o en Cancelar para quedarte con $InstalledVersion." \
  "Une version plus récente de PicturePlayoff ($InstalledVersion) est installée sur cet ordinateur. Ce programme la remplace par l’ancienne version ${VERSION}.$\r$\n$\r$\nVos parties, personnes et paramètres sont conservés, mais une ancienne version peut ne pas comprendre tout ce qu’une plus récente a enregistré.$\r$\n$\r$\nCliquez sur Suivant pour revenir à ${VERSION}, ou sur Annuler pour garder $InstalledVersion." \
  "Auf diesem Computer ist ein neueres PicturePlayoff ($InstalledVersion) installiert. Es wird durch das ältere ${VERSION} ersetzt.$\r$\n$\r$\nDeine Spiele, Personen und Einstellungen bleiben erhalten, aber eine ältere Version versteht vielleicht nicht alles, was eine neuere gespeichert hat.$\r$\n$\r$\nKlicke auf „Weiter“, um zu ${VERSION} zurückzukehren, oder auf „Abbrechen“, um $InstalledVersion zu behalten." \
  "На этом компьютере установлен более новый PicturePlayoff ($InstalledVersion). Вместо него установится прежняя версия ${VERSION}.$\r$\n$\r$\nВаши игры, люди и настройки сохранятся, но прежняя версия может понять не всё, что сохранила новая.$\r$\n$\r$\nНажмите «Далее», чтобы вернуться к ${VERSION}, или «Отмена», чтобы оставить $InstalledVersion." \
  "这台电脑上安装的 PicturePlayoff 版本更新（$InstalledVersion）。现在会用较旧的 ${VERSION} 替换它。$\r$\n$\r$\n你的游戏、人物和设置都会保留，但旧版本可能无法识别新版本保存的全部内容。$\r$\n$\r$\n点击“下一步”换回 ${VERSION}，或点击“取消”保留 $InstalledVersion。"

; ------------------------------------------------------------- who it's for
!insertmacro TEXT ScopeTitle \
  "Who is PicturePlayoff for?" \
  "¿Para quién es PicturePlayoff?" \
  "Pour qui installer PicturePlayoff ?" \
  "Für wen ist PicturePlayoff?" \
  "Для кого установить PicturePlayoff?" \
  "为谁安装 PicturePlayoff？"

!insertmacro TEXT ScopeSubtitle \
  "Choose who can use it on this computer." \
  "Elige quién puede usarlo en esta computadora." \
  "Choisissez qui peut l’utiliser sur cet ordinateur." \
  "Wähle, wer es auf diesem Computer benutzen kann." \
  "Выберите, кто сможет пользоваться игрой на этом компьютере." \
  "选择谁可以在这台电脑上使用它。"

!insertmacro TEXT ScopeMe \
  "Just me (recommended)" \
  "Solo yo (recomendado)" \
  "Seulement moi (recommandé)" \
  "Nur für mich (empfohlen)" \
  "Только для меня (рекомендуется)" \
  "仅自己（推荐）"

!insertmacro TEXT ScopeMeHint \
  "Needs no administrator. When you first start the game, Windows asks whether it may use the network: allow it on private networks, so that phones can join." \
  "No necesita un administrador. La primera vez que inicies el juego, Windows preguntará si puede usar la red: permítelo en las redes privadas para que los teléfonos puedan unirse." \
  "Sans administrateur. Au premier lancement du jeu, Windows demande s’il peut utiliser le réseau : autorisez-le sur les réseaux privés pour que les téléphones puissent rejoindre." \
  "Braucht keinen Administrator. Beim ersten Start fragt Windows, ob das Spiel das Netzwerk nutzen darf: Erlaube es für private Netzwerke, damit Handys mitspielen können." \
  "Права администратора не нужны. При первом запуске Windows спросит, можно ли игре работать с сетью: разрешите доступ в частных сетях, чтобы телефоны могли подключиться." \
  "不需要管理员。第一次启动游戏时，Windows 会询问是否允许它使用网络：请在专用网络上允许，这样手机才能加入。"

!insertmacro TEXT ScopeAll \
  "Everyone who uses this computer" \
  "Todas las personas que usan esta computadora" \
  "Toutes les personnes qui utilisent cet ordinateur" \
  "Für alle, die diesen Computer benutzen" \
  "Для всех, кто пользуется этим компьютером" \
  "使用这台电脑的所有人"

!insertmacro TEXT ScopeAllHint \
  "Needs an administrator. Phones on your private network can join right away: PicturePlayoff is added to the apps that Windows Firewall allows. Everyone has games and settings of their own." \
  "Necesita un administrador. Los teléfonos de tu red privada pueden unirse enseguida: PicturePlayoff se agrega a las aplicaciones que permite el Firewall de Windows. Cada persona tiene sus propias partidas y ajustes." \
  "Demande un administrateur. Les téléphones de votre réseau privé peuvent rejoindre tout de suite : PicturePlayoff est ajouté aux applications autorisées par le Pare-feu Windows. Chacun a ses propres parties et paramètres." \
  "Braucht einen Administrator. Handys in deinem privaten Netzwerk können sofort mitspielen: PicturePlayoff wird zu den Apps hinzugefügt, die die Windows-Firewall zulässt. Alle haben ihre eigenen Spiele und Einstellungen." \
  "Нужны права администратора. Телефоны в вашей частной сети смогут подключиться сразу: брандмауэр Windows пропустит PicturePlayoff. У каждого будут свои игры и настройки." \
  "需要管理员。专用网络上的手机可以直接加入：PicturePlayoff 会添加到 Windows 防火墙允许的应用中。每个人都有自己的游戏和设置。"

!insertmacro TEXT NeedsAdministrator \
  "Windows didn't get an administrator's approval, and PicturePlayoff can't be installed for everyone without it." \
  "Windows no obtuvo la aprobación de un administrador, y sin ella PicturePlayoff no se puede instalar para todos." \
  "Windows n’a pas obtenu l’accord d’un administrateur, et PicturePlayoff ne peut pas être installé pour tout le monde sans lui." \
  "Windows hat keine Zustimmung eines Administrators erhalten, und ohne sie lässt sich PicturePlayoff nicht für alle installieren." \
  "Windows не получила разрешения администратора, а без него установить PicturePlayoff для всех нельзя." \
  "Windows 没有得到管理员的许可，而没有许可就无法为所有人安装 PicturePlayoff。"

; ---------------------------------------------------------------- the folder
!insertmacro TEXT FolderNew \
  "PicturePlayoff goes into the folder below. To put it somewhere else, on another drive for example, click Browse and pick a folder." \
  "PicturePlayoff se instalará en la carpeta de abajo. Para ponerlo en otro lugar, por ejemplo en otra unidad, haz clic en Examinar y elige una carpeta." \
  "PicturePlayoff sera installé dans le dossier ci-dessous. Pour le mettre ailleurs, sur un autre disque par exemple, cliquez sur Parcourir et choisissez un dossier." \
  "PicturePlayoff kommt in den Ordner unten. Wenn es woanders hin soll, zum Beispiel auf ein anderes Laufwerk, klicke auf „Durchsuchen“ und wähle einen Ordner." \
  "PicturePlayoff установится в папку, указанную ниже. Чтобы выбрать другое место, например другой диск, нажмите «Обзор» и укажите папку." \
  "PicturePlayoff 会安装到下面的文件夹。如果想装到别处，比如另一个磁盘，请点击“浏览”并选择文件夹。"

!insertmacro TEXT FolderUpdate \
  "PicturePlayoff is in the folder below, and stays there. To move it, to another drive for example, click Browse and pick a folder: the old copy is removed, and your games stay." \
  "PicturePlayoff está en la carpeta de abajo y se queda ahí. Para moverlo, por ejemplo a otra unidad, haz clic en Examinar y elige una carpeta: la copia anterior se elimina y tus partidas se conservan." \
  "PicturePlayoff est dans le dossier ci-dessous et y reste. Pour le déplacer, sur un autre disque par exemple, cliquez sur Parcourir et choisissez un dossier : l’ancienne copie est supprimée, vos parties sont conservées." \
  "PicturePlayoff liegt im Ordner unten und bleibt dort. Um es zu verschieben, zum Beispiel auf ein anderes Laufwerk, klicke auf „Durchsuchen“ und wähle einen Ordner: Die alte Kopie wird entfernt, deine Spiele bleiben erhalten." \
  "PicturePlayoff находится в папке, указанной ниже, и останется там. Чтобы перенести его, например на другой диск, нажмите «Обзор» и укажите папку: прежняя копия удалится, а игры сохранятся." \
  "PicturePlayoff 在下面的文件夹里，更新后也留在那里。如果想移动它，比如移到另一个磁盘，请点击“浏览”并选择文件夹：旧的程序会被删除，你的游戏会保留。"

!insertmacro TEXT FolderNotEmpty \
  "There are other files in this folder:$\r$\n$INSTDIR$\r$\n$\r$\nClick OK to make a PicturePlayoff folder in it, or Cancel to pick another one." \
  "Hay otros archivos en esta carpeta:$\r$\n$INSTDIR$\r$\n$\r$\nHaz clic en Aceptar para crear dentro una carpeta PicturePlayoff, o en Cancelar para elegir otra." \
  "Il y a d’autres fichiers dans ce dossier :$\r$\n$INSTDIR$\r$\n$\r$\nCliquez sur OK pour y créer un dossier PicturePlayoff, ou sur Annuler pour en choisir un autre." \
  "In diesem Ordner sind andere Dateien:$\r$\n$INSTDIR$\r$\n$\r$\nKlicke auf „OK“, um darin einen Ordner „PicturePlayoff“ anzulegen, oder auf „Abbrechen“, um einen anderen zu wählen." \
  "В этой папке есть другие файлы:$\r$\n$INSTDIR$\r$\n$\r$\nНажмите «ОК», чтобы создать в ней папку PicturePlayoff, или «Отмена», чтобы выбрать другую." \
  "这个文件夹里有其他文件：$\r$\n$INSTDIR$\r$\n$\r$\n点击“确定”在其中新建一个 PicturePlayoff 文件夹，或点击“取消”另选一个。"

!insertmacro TEXT FolderReadOnly \
  "Windows doesn't let this installer write to this folder:$\r$\n$INSTDIR$\r$\n$\r$\nPick another one. Folders like Program Files need an administrator: they work when PicturePlayoff is installed for everyone." \
  "Windows no permite que este instalador escriba en esta carpeta:$\r$\n$INSTDIR$\r$\n$\r$\nElige otra. Las carpetas como Archivos de programa necesitan un administrador: sirven cuando PicturePlayoff se instala para todos." \
  "Windows ne permet pas à ce programme d’écrire dans ce dossier :$\r$\n$INSTDIR$\r$\n$\r$\nChoisissez-en un autre. Les dossiers comme Program Files demandent un administrateur : ils conviennent quand PicturePlayoff est installé pour tout le monde." \
  "Windows lässt diesen Installer nicht in diesen Ordner schreiben:$\r$\n$INSTDIR$\r$\n$\r$\nWähle einen anderen. Ordner wie „Programme“ brauchen einen Administrator: Sie gehen, wenn PicturePlayoff für alle installiert wird." \
  "Windows не разрешает этому установщику записывать в папку:$\r$\n$INSTDIR$\r$\n$\r$\nВыберите другую. Для таких папок, как Program Files, нужны права администратора: они подходят, когда PicturePlayoff устанавливают для всех." \
  "Windows 不允许此安装程序写入这个文件夹：$\r$\n$INSTDIR$\r$\n$\r$\n请另选一个。像 Program Files 这样的文件夹需要管理员：为所有人安装 PicturePlayoff 时才能使用。"

; -------------------------------------------------------------- installing it
!insertmacro TEXT NeedsWindows \
  "PicturePlayoff needs Windows 10 or 11, 64-bit. This computer has an older or a 32-bit Windows." \
  "PicturePlayoff necesita Windows 10 u 11 de 64 bits. Esta computadora tiene un Windows más antiguo o de 32 bits." \
  "PicturePlayoff demande Windows 10 ou 11, 64 bits. Cet ordinateur a une version plus ancienne ou 32 bits de Windows." \
  "PicturePlayoff braucht Windows 10 oder 11 mit 64 Bit. Dieser Computer hat ein älteres Windows oder eines mit 32 Bit." \
  "PicturePlayoff работает на 64-разрядных Windows 10 и 11. На этом компьютере более старая или 32-разрядная Windows." \
  "PicturePlayoff 需要 64 位的 Windows 10 或 11。这台电脑的 Windows 版本较旧，或是 32 位的。"

!insertmacro TEXT CloseIt \
  "PicturePlayoff is running. Click OK to close it and go on. Everyone who is playing is disconnected." \
  "PicturePlayoff está en marcha. Haz clic en Aceptar para cerrarlo y continuar. Todas las personas que estén jugando se desconectarán." \
  "PicturePlayoff est lancé. Cliquez sur OK pour le fermer et continuer. Toutes les personnes en train de jouer seront déconnectées." \
  "PicturePlayoff läuft gerade. Klicke auf „OK“, um es zu schließen und fortzufahren. Alle, die gerade spielen, werden getrennt." \
  "PicturePlayoff запущен. Нажмите «ОК», чтобы закрыть его и продолжить. Все, кто сейчас играет, отключатся." \
  "PicturePlayoff 正在运行。点击“确定”将它关闭并继续。正在玩的人都会断开连接。"

!insertmacro TEXT Closing \
  "Closing PicturePlayoff..." \
  "Cerrando PicturePlayoff..." \
  "Fermeture de PicturePlayoff..." \
  "PicturePlayoff wird geschlossen..." \
  "Закрываем PicturePlayoff..." \
  "正在关闭 PicturePlayoff..."

!insertmacro TEXT StillRunning \
  "PicturePlayoff is still running, maybe in someone else's account. Close its window, then click Retry." \
  "PicturePlayoff sigue en marcha, quizá en la cuenta de otra persona. Cierra su ventana y haz clic en Reintentar." \
  "PicturePlayoff est toujours lancé, peut-être dans le compte de quelqu’un d’autre. Fermez sa fenêtre, puis cliquez sur Réessayer." \
  "PicturePlayoff läuft noch, vielleicht im Konto einer anderen Person. Schließe sein Fenster und klicke dann auf „Wiederholen“." \
  "PicturePlayoff всё ещё запущен, возможно, в другой учётной записи. Закройте его окно и нажмите «Повтор»." \
  "PicturePlayoff 还在运行，可能是在别人的账户里。请关闭它的窗口，然后点击“重试”。"

!insertmacro TEXT FilesInUse \
  "Another program is using some of PicturePlayoff's files. Close it, or restart the computer, then click Retry." \
  "Otro programa está usando algunos archivos de PicturePlayoff. Ciérralo o reinicia la computadora y haz clic en Reintentar." \
  "Un autre programme utilise des fichiers de PicturePlayoff. Fermez-le ou redémarrez l’ordinateur, puis cliquez sur Réessayer." \
  "Ein anderes Programm benutzt Dateien von PicturePlayoff. Schließe es oder starte den Computer neu und klicke dann auf „Wiederholen“." \
  "Файлы PicturePlayoff заняты другой программой. Закройте её или перезагрузите компьютер и нажмите «Повтор»." \
  "另一个程序正在使用 PicturePlayoff 的文件。请关闭它，或重启电脑，然后点击“重试”。"

!insertmacro TEXT Preparing \
  "Preparing PicturePlayoff for a quick start..." \
  "Preparando PicturePlayoff para que arranque rápido..." \
  "Préparation de PicturePlayoff pour un démarrage rapide..." \
  "PicturePlayoff wird für einen schnellen Start vorbereitet..." \
  "Готовим PicturePlayoff к быстрому запуску..." \
  "正在准备 PicturePlayoff，让它启动得更快..."

; -------------------------------------------------------------- the last page
; Both have to fit into 7 lines of about 50 letters: the rest would be cut off.
!insertmacro TEXT FinishMe \
  "PicturePlayoff is installed. Start it from the Start menu: a small window shows how players join. Closing it stops the game.$\r$\n$\r$\nIf Windows asks about the network, allow private networks, or phones can't join." \
  "PicturePlayoff está instalado. Inícialo desde el menú Inicio: una ventana pequeña muestra cómo unirse. Si la cierras, el juego se detiene.$\r$\n$\r$\nSi Windows pregunta por la red, permite las redes privadas; si no, los teléfonos no podrán unirse." \
  "PicturePlayoff est installé. Lancez-le depuis le menu Démarrer : une petite fenêtre montre comment rejoindre. La fermer arrête le jeu.$\r$\n$\r$\nQuand Windows demande l’accès au réseau, autorisez les réseaux privés, sinon les téléphones ne pourront pas rejoindre." \
  "PicturePlayoff ist installiert. Starte es über das Startmenü: Ein kleines Fenster zeigt, wie man mitspielt. Schließt du es, wird das Spiel beendet.$\r$\n$\r$\nFragt Windows nach dem Netzwerk, erlaube private Netzwerke, sonst können Handys nicht mitspielen." \
  "PicturePlayoff установлен. Запустите его из меню «Пуск»: небольшое окно покажет, как подключиться. Если его закрыть, игра остановится.$\r$\n$\r$\nЕсли Windows спросит о сети, разрешите частные сети, иначе телефоны не смогут подключиться." \
  "PicturePlayoff 已安装。从“开始”菜单启动它：一个小窗口会显示如何加入。关闭这个窗口就会停止游戏。$\r$\n$\r$\n如果 Windows 询问网络，请允许专用网络，否则手机无法加入。"

!insertmacro TEXT FinishAll \
  "PicturePlayoff is installed for everyone who uses this computer. Start it from the Start menu: a small window shows how players join. Closing it stops the game." \
  "PicturePlayoff está instalado para todas las personas que usan esta computadora. Inícialo desde el menú Inicio: una ventana pequeña muestra cómo unirse. Si la cierras, el juego se detiene." \
  "PicturePlayoff est installé pour toutes les personnes qui utilisent cet ordinateur. Lancez-le depuis le menu Démarrer : une petite fenêtre montre comment rejoindre. La fermer arrête le jeu." \
  "PicturePlayoff ist für alle installiert, die diesen Computer benutzen. Starte es über das Startmenü: Ein kleines Fenster zeigt, wie man mitspielt. Schließt du es, wird das Spiel beendet." \
  "PicturePlayoff установлен для всех, кто пользуется этим компьютером. Запустите его из меню «Пуск»: небольшое окно покажет, как подключиться. Если его закрыть, игра остановится." \
  "PicturePlayoff 已为使用这台电脑的所有人安装。从“开始”菜单启动它：一个小窗口会显示如何加入。关闭这个窗口就会停止游戏。"

!insertmacro TEXT StartNow \
  "Start PicturePlayoff now" \
  "Iniciar PicturePlayoff ahora" \
  "Lancer PicturePlayoff maintenant" \
  "PicturePlayoff jetzt starten" \
  "Запустить PicturePlayoff" \
  "立即启动 PicturePlayoff"

!insertmacro TEXT DesktopShortcut \
  "Put a shortcut on the desktop" \
  "Poner un acceso directo en el escritorio" \
  "Placer un raccourci sur le Bureau" \
  "Verknüpfung auf dem Desktop anlegen" \
  "Создать ярлык на рабочем столе" \
  "在桌面上创建快捷方式"

!insertmacro TEXT ShortcutComment \
  "Start the PicturePlayoff game" \
  "Iniciar el juego PicturePlayoff" \
  "Lancer le jeu PicturePlayoff" \
  "Das Spiel PicturePlayoff starten" \
  "Запустить игру PicturePlayoff" \
  "启动 PicturePlayoff 游戏"

; ------------------------------------------------------------ uninstalling it
!insertmacro TEXT RemoveTitle \
  "Uninstall PicturePlayoff" \
  "Desinstalar PicturePlayoff" \
  "Désinstaller PicturePlayoff" \
  "PicturePlayoff deinstallieren" \
  "Удаление PicturePlayoff" \
  "卸载 PicturePlayoff"

!insertmacro TEXT RemoveSubtitle \
  "Remove PicturePlayoff from this computer." \
  "Quitar PicturePlayoff de esta computadora." \
  "Retirer PicturePlayoff de cet ordinateur." \
  "PicturePlayoff von diesem Computer entfernen." \
  "Удалить PicturePlayoff с этого компьютера." \
  "从这台电脑上移除 PicturePlayoff。"

!insertmacro TEXT RemoveFrom \
  "PicturePlayoff is removed from this folder:$\r$\n$INSTDIR" \
  "PicturePlayoff se quitará de esta carpeta:$\r$\n$INSTDIR" \
  "PicturePlayoff sera retiré de ce dossier :$\r$\n$INSTDIR" \
  "PicturePlayoff wird aus diesem Ordner entfernt:$\r$\n$INSTDIR" \
  "PicturePlayoff будет удалён из этой папки:$\r$\n$INSTDIR" \
  "将从这个文件夹中移除 PicturePlayoff：$\r$\n$INSTDIR"

!insertmacro TEXT RemoveData \
  "Also delete my games, pictures, people photos and settings (including saved API keys)" \
  "Eliminar también mis partidas, imágenes, fotos de personas y ajustes (incluidas las claves API guardadas)" \
  "Supprimer aussi mes parties, images, photos de personnes et paramètres (y compris les clés API enregistrées)" \
  "Auch meine Spiele, Bilder, Fotos von Personen und Einstellungen löschen (mit den gespeicherten API-Schlüsseln)" \
  "Удалить и мои игры, картинки, фотографии людей и настройки (в том числе сохранённые ключи API)" \
  "同时删除我的游戏、图片、人物照片和设置（包括已保存的 API 密钥）"

!insertmacro TEXT RemoveDataHint \
  "They are in $DataFolder. Deleting them can't be undone. Leave the box empty to keep them for the next time you install PicturePlayoff." \
  "Están en $DataFolder. Si los eliminas, no se pueden recuperar. Deja la casilla vacía para conservarlos para la próxima vez que instales PicturePlayoff." \
  "Ils sont dans $DataFolder. Leur suppression est définitive. Laissez la case vide pour les retrouver à la prochaine installation de PicturePlayoff." \
  "Sie liegen in $DataFolder. Das Löschen lässt sich nicht rückgängig machen. Lass das Kästchen leer, um sie für die nächste Installation von PicturePlayoff zu behalten." \
  "Они лежат в папке $DataFolder. Удалённое нельзя вернуть. Не ставьте галочку, чтобы сохранить их до следующей установки PicturePlayoff." \
  "它们在 $DataFolder 里。删除后无法恢复。不勾选就会保留，下次安装 PicturePlayoff 时还能使用。"

!insertmacro TEXT RemoveNeedsAdministrator \
  "Windows didn't get an administrator's approval, and this copy of PicturePlayoff can't be removed without it." \
  "Windows no obtuvo la aprobación de un administrador, y sin ella esta copia de PicturePlayoff no se puede quitar." \
  "Windows n’a pas obtenu l’accord d’un administrateur, et cette copie de PicturePlayoff ne peut pas être retirée sans lui." \
  "Windows hat keine Zustimmung eines Administrators erhalten, und ohne sie lässt sich diese Kopie von PicturePlayoff nicht entfernen." \
  "Windows не получила разрешения администратора, а без него удалить эту копию PicturePlayoff нельзя." \
  "Windows 没有得到管理员的许可，而没有许可就无法移除这个 PicturePlayoff。"
