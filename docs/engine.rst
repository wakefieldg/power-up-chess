UCI/XBoard engine communication
===============================

The `Universal chess interface (UCI) <https://backscattering.de/chess/uci/>`_
and `XBoard protocol <https://www.gnu.org/software/xboard/engine-intf.html>`_
are standards for communicating with chess engines. This module
implements an abstraction for playing moves and analysing positions with
both kinds of engines.

.. warning::
    Many popular chess engines make no guarantees, not even memory
    safety, when parameters and positions are not completely
    :func:`valid <powerup_chess.Board.is_valid()>`. This module tries to deal with
    benign misbehaving engines, but ultimately they are executables running
    on your system.

The preferred way to use the API is with an
`asyncio <https://docs.python.org/3/library/asyncio.html>`_ event loop.
The examples also show a synchronous wrapper
:class:`~powerup_chess.engine.SimpleEngine` that automatically spawns an event loop
in the background.
:class:`~powerup_chess.engine.SimpleEngine` methods block until there is a result.

Playing
-------

Example: Let Stockfish play against itself, 100 milliseconds per move.

.. code-block:: python
   :caption: Using synchronous :class:`~powerup_chess.engine.SimpleEngine`

    import powerup_chess
    import powerup_chess.engine

    engine = powerup_chess.engine.SimpleEngine.popen_uci(r"C:\Users\xxxxx\Downloads\stockfish\stockfish-windows-x86-64-universal.exe")

    board = powerup_chess.Board()
    while not board.is_game_over():
        result = engine.play(board, powerup_chess.engine.Limit(time=0.1))
        board.push(result.move)

    engine.quit()

.. code-block:: python
   :caption: Using asyncio

    import asyncio
    import powerup_chess
    import powerup_chess.engine

    async def main() -> None:
        transport, engine = await powerup_chess.engine.popen_uci(r"C:\Users\xxxxx\Downloads\stockfish\stockfish-windows-x86-64-universal.exe")

        board = powerup_chess.Board()
        while not board.is_game_over():
            result = await engine.play(board, powerup_chess.engine.Limit(time=0.1))
            board.push(result.move)

        await engine.quit()

    asyncio.run(main())

.. autoclass:: powerup_chess.engine.Protocol
    :members: play

.. autoclass:: powerup_chess.engine.Limit
    :members:

.. autoclass:: powerup_chess.engine.PlayResult
    :members:

.. autoclass:: powerup_chess.engine.Protocol
    :members: send_opponent_information

.. autoclass:: powerup_chess.engine.Opponent
    :members:

.. autoclass:: powerup_chess.engine.Protocol
    :members: send_game_result

Analysing and evaluating a position
-----------------------------------

Example:

.. code-block:: python
   :caption: Using synchronous :class:`~powerup_chess.engine.SimpleEngine`

    import powerup_chess
    import powerup_chess.engine

    engine = powerup_chess.engine.SimpleEngine.popen_uci("/usr/bin/stockfish")

    board = powerup_chess.Board()
    info = engine.analyse(board, powerup_chess.engine.Limit(time=0.1))
    print("Score:", info["score"])
    # Score: PovScore(Cp(+20), WHITE)

    board = powerup_chess.Board("r1bqkbnr/p1pp1ppp/1pn5/4p3/2B1P3/5Q2/PPPP1PPP/RNB1K1NR w KQkq - 2 4")
    info = engine.analyse(board, powerup_chess.engine.Limit(depth=20))
    print("Score:", info["score"])
    # Score: PovScore(Mate(+1), WHITE)

    engine.quit()

.. code-block:: python
   :caption: Using asyncio

    import asyncio
    import powerup_chess
    import powerup_chess.engine

    async def main() -> None:
        transport, engine = await powerup_chess.engine.popen_uci("/usr/bin/stockfish")

        board = powerup_chess.Board()
        info = await engine.analyse(board, powerup_chess.engine.Limit(time=0.1))
        print(info["score"])
        # Score: PovScore(Cp(+20), WHITE)

        board = powerup_chess.Board("r1bqkbnr/p1pp1ppp/1pn5/4p3/2B1P3/5Q2/PPPP1PPP/RNB1K1NR w KQkq - 2 4")
        info = await engine.analyse(board, powerup_chess.engine.Limit(depth=20))
        print(info["score"])
        # Score: PovScore(Mate(+1), WHITE)

        await engine.quit()

    asyncio.run(main())

.. autoclass:: powerup_chess.engine.Protocol
    :members: analyse

.. autoclass:: powerup_chess.engine.InfoDict

.. autoclass:: powerup_chess.engine.PovScore
    :members:

.. autoclass:: powerup_chess.engine.Score
    :members:

.. autoclass:: powerup_chess.engine.PovWdl
    :members:

.. autoclass:: powerup_chess.engine.Wdl
    :members:

Indefinite or infinite analysis
-------------------------------

Example: Stream information from the engine and stop on an arbitrary condition.

.. code-block:: python
   :caption: Using synchronous :class:`~powerup_chess.engine.SimpleEngine`

    import powerup_chess
    import powerup_chess.engine

    engine = powerup_chess.engine.SimpleEngine.popen_uci("/usr/bin/stockfish")

    with engine.analysis(powerup_chess.Board()) as analysis:
        for info in analysis:
            print(info.get("score"), info.get("pv"))

            # Arbitrary stop condition.
            if info.get("seldepth", 0) > 20:
                break

    engine.quit()

.. code-block:: python
   :caption: Using asyncio

    import asyncio
    import powerup_chess
    import powerup_chess.engine

    async def main() -> None:
        transport, engine = await powerup_chess.engine.popen_uci("/usr/bin/stockfish")

        with await engine.analysis(powerup_chess.Board()) as analysis:
            async for info in analysis:
                print(info.get("score"), info.get("pv"))

                # Arbitrary stop condition.
                if info.get("seldepth", 0) > 20:
                    break

        await engine.quit()

    asyncio.run(main())

.. autoclass:: powerup_chess.engine.Protocol
    :members: analysis

.. autoclass:: powerup_chess.engine.AnalysisResult
    :members:

.. autoclass:: powerup_chess.engine.BestMove
    :members:

Options
-------

:func:`~powerup_chess.Protocol.configure()`,
:func:`~powerup_chess.Protocol.play()`,
:func:`~powerup_chess.Protocol.analyse()` and
:func:`~powerup_chess.Protocol.analysis()` accept a dictionary of options.

.. code-block:: python
   :caption: Using synchronous :class:`~powerup_chess.engine.SimpleEngine`

    import powerup_chess.engine

    engine = powerup_chess.engine.SimpleEngine.popen_uci("/usr/bin/stockfish")

    # Check available options.
    engine.options["Hash"]
    # Option(name='Hash', type='spin', default=16, min=1, max=131072, var=[])

    # Set an option.
    engine.configure({"Hash": 32})

    # [...]

.. code-block:: python
   :caption: Using asyncio

    import asyncio
    import powerup_chess.engine

    async def main() -> None:
        transport, engine = await powerup_chess.engine.popen_uci("/usr/bin/stockfish")

        # Check available options.
        print(engine.options["Hash"])
        # Option(name='Hash', type='spin', default=16, min=1, max=131072, var=[])

        # Set an option.
        await engine.configure({"Hash": 32})

        # [...]

    asyncio.run(main())

.. autoclass:: powerup_chess.engine.Protocol
    :members: options, configure

.. autoclass:: powerup_chess.engine.Option
    :members:

Logging
-------

Communication is logged with debug level on a logger named ``powerup_chess.engine``.
Debug logs are useful while troubleshooting. Please also provide them
when submitting bug reports.

.. code:: python

    import logging

    # Enable debug logging.
    logging.basicConfig(level=logging.DEBUG)

AsyncSSH
--------

:class:`powerup_chess.engine.Protocol` can also be used with
`AsyncSSH <https://asyncssh.readthedocs.io/en/latest/>`_ (since 1.16.0)
to communicate with an engine on a remote computer.

.. code:: python

    import asyncio
    import asyncssh
    import powerup_chess
    import powerup_chess.engine

    async def main() -> None:
        async with asyncssh.connect("localhost") as conn:
            channel, engine = await conn.create_subprocess(powerup_chess.engine.UciProtocol, "/usr/bin/stockfish")
            await engine.initialize()

            # Play, analyse, ...
            await engine.ping()

    asyncio.run(main())

Reference
---------

.. autoclass:: powerup_chess.engine.EngineError

.. autoclass:: powerup_chess.engine.EngineTerminatedError

.. autoclass:: powerup_chess.engine.AnalysisComplete

.. autofunction:: powerup_chess.engine.popen_uci

.. autofunction:: powerup_chess.engine.popen_xboard

.. autoclass:: powerup_chess.engine.Protocol
    :members: id, returncode, initialize, ping, quit

.. autoclass:: powerup_chess.engine.UciProtocol

.. autoclass:: powerup_chess.engine.XBoardProtocol

.. autoclass:: powerup_chess.engine.SimpleEngine
    :members:

.. autoclass:: powerup_chess.engine.SimpleAnalysisResult
    :members:
