-module(tcp_server).
-compile(export_all).

%https://www.erlang.org/doc/apps/kernel/gen_tcp.html

% todos:
%-------------
% worker for each connection?
% keep-alive?
% chunkify upcoming requests?
% store client states?

process(Data) ->
    io:format("Data: ~p~n", [Data]),
    <<"Sending you answer!">>.

loop(S) ->
    inet:setopts(S,[{active,once}]),
    receive
        {tcp,S,Data} ->
            Answer = process(Data),
            gen_tcp:send(S,Answer),
            loop(S);
        {tcp_closed,S} ->
            io:format("Socket ~w closed [~w]~n",[S,self()]),
            ok
    end.

accept_loop(LS) ->
    case gen_tcp:accept(LS) of
        {ok, S} ->
            WorkerPid = spawn(?MODULE, loop, [S]),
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

main() ->
    LPort = 5678,
    % case gen_tcp:listen(LPort,[{active, false},{packet,2}]) of
    case gen_tcp:listen(LPort, [binary, {packet, 2}, {active, false}, {reuseaddr, true}]) of
        {ok, ListenSock} ->
            persistent_term:put(server_socket, ListenSock),
            % start_servers(Num,ListenSock),
            spawn(?MODULE, accept_loop,[ListenSock]),
            {ok, Port} = inet:port(ListenSock),
            Port;
        {error,Reason} ->
            {error,Reason}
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
