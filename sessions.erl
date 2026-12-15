-module(sessions).
-export([start/0, create/1, find/1, delete/1]).

%% Creates the table in its own process, so it outlives any connection.
start() ->
    case ets:whereis(sessions) of
        undefined ->
            Parent = self(),
            spawn(fun() ->
                ets:new(sessions, [named_table, public, {read_concurrency, true}]),
                Parent ! sessions_ready,
                timer:sleep(infinity)
            end),
            receive sessions_ready -> ok end;
        _ ->
            ok
    end.

create(Pid) ->
    Token = binary:encode_hex(crypto:strong_rand_bytes(16)),
    ets:insert(sessions, {Token, Pid}),
    Token.

find(Token) ->
    case ets:lookup(sessions, Token) of
        [{_, Pid}] ->
            case is_process_alive(Pid) of
                true -> {ok, Pid};
                false -> not_found
            end;
        [] ->
            not_found
    end.

delete(Token) ->
    ets:delete(sessions, Token).