-module(tcp_server).
-compile(export_all).

%https://www.erlang.org/doc/apps/kernel/gen_tcp.html

% todos:
%-------------
% keep-alive?
% chunkify upcoming requests?
% store client states?

process(Data) ->
    io:format("Data: ~p~n", [Data]),
    <<"Sending you answer!">>.

% store user state here
worker(Sock) ->
    receive
        start ->
            Token = sessions:create(self()),
            gen_tcp:send(Sock, <<"Your ID is: ", Token/binary>>),
            loop(Sock, Token)
    end.

loop(Sock, Token) ->
    inet:setopts(Sock, [{active, once}]),
    receive
        {tcp, Sock, <<Time:64/float, Ax:32/float, Ay:32/float, Az:32/float,
                      Gx:32/float, Gy:32/float, Gz:32/float>>} ->
            io:format("SOCK: | (~p) | PID: (~p) | TOKEN: (~p) ~n", [Sock, self(), Token]),
            io:format("hello!~n", []),
            io:format("~.3f acc=~w gyro=~w~n",
                      [Time, {Ax, Ay, Az}, {Gx, Gy, Gz}]),
            ?MODULE:loop(Sock, Token);
        {tcp, Sock, Other} ->
            io:format("Unexpected data (~p bytes): ~p~n",
                      [byte_size(Other), Other]),
            ?MODULE:loop(Sock, Token);
        {tcp_closed, Sock} ->
            sessions:delete(Token),
            io:format("Socket ~w closed [~w]~n", [Sock, self()]);
        {tcp_error, Sock, Reason} ->
            sessions:delete(Token),
            io:format("Socket ~w error: ~p~n", [Sock, Reason])
    end.

accept_loop(LS) ->
    case gen_tcp:accept(LS) of
        {ok, S} ->
            WorkerPid = spawn(?MODULE, worker, [S]),
            case gen_tcp:controlling_process(S, WorkerPid) of
                ok ->
                    WorkerPid ! start;
                {error, Reason} ->
                    io:format("ownership transfer failed: ~p~n", [Reason]),
                    gen_tcp:close(S),
                    exit(WorkerPid, kill)
            end,
            accept_loop(LS);
        Other ->
            io:format("Accept returned ~p~n", [Other]),
            ok
    end.

start() ->
    LPort = 5678,
    sessions:start(),
    case gen_tcp:listen(LPort, [binary, {packet, 2}, {active, false}, {reuseaddr, true}]) of
        {ok, ListenSock} ->
            persistent_term:put(server_socket, ListenSock),
            spawn(?MODULE, accept_loop,[ListenSock]),
            {ok, Port} = inet:port(ListenSock),
            Port;
        {error,Reason} ->
            {error,Reason}
    end.

restart() ->
    case c:c(?MODULE) of
        {ok, _} ->
            ?MODULE:stop(),
            ?MODULE:start();
        Error ->
            Error
    end.

stop() ->
    case persistent_term:get(server_socket, undefined) of
        undefined ->
            io:format("Server is not running~n"),
            ok;
        ListenSock ->
            gen_tcp:close(ListenSock),
            persistent_term:erase(server_socket),
            io:format("Server stopped. Port released.~n"),
            ok
    end.
